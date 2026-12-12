"""Raw spectra, frozen cell previews and persistent extraction/review for HTTP."""
# ruff: noqa: RUF001

import json
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
from threading import BoundedSemaphore
from uuid import uuid4

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from scMM.plot.presentation import style_figure
from scMM.plot.raw import _peak_preserving_downsample, cell_detection_figure
from scMM.plugins._extraction import normalize_selection, selected_packages

from . import mz_lists
from .cell_preview import initialize_ranges, stop_preview_job, submit_preview
from .parameters import automatic_mz_range
from .preview_cache import file_identity
from .processing import ProcessingParameters
from .project_batch import (
    batches,
    preflight,
    prepared_profiles,
    read_batch,
    reviewed_dataset,
    stop_after_current,
    submit,
)
from .projects import sample_parameters
from .raw_preview import RawPreviewService
from .web_support import figure_view, table_view

_LOCKMASS_SLOT = BoundedSemaphore(1)


def validated_parameters(values, plugins):
    try:
        result = ProcessingParameters(**values).to_dict()
        if "method_plugins" in result:
            result["method_plugins"] = normalize_selection(result["method_plugins"], plugins)
        return result
    except TypeError as exc:
        raise ValueError(f"提取参数不合法：{exc}") from exc


class RawWorkflow:
    def edit_parameters(
        self,
        identity,
        revision,
        parameters,
        sample_id=None,
        *,
        strategy=None,
        merge_ppm=None,
        auto_ranges=None,
        cell_type=None,
    ):
        def action(workspace):
            project = workspace.require_project()
            values = validated_parameters(parameters, self.plugins)
            if strategy == "list":
                mz_lists.snapshot(project)
            if sample_id:
                if values.pop("method_plugins", {}) != project.manifest["parameters"].get(
                    "method_plugins", {}
                ):
                    raise ValueError("提取方法为项目级设置，请选择应用到项目默认。")
                sample = self.sample(project, sample_id)
                sample.update(parameters=values, manual_parameters=True)
            else:
                project.manifest.update(parameters=values, manual_parameters=True)
            if strategy is not None:
                project.manifest["feature_strategy"] = strategy
            if merge_ppm is not None:
                project.manifest["feature_merge_ppm"] = merge_ppm
            if auto_ranges is not None:
                project.manifest["auto_ranges"] = auto_ranges
            if cell_type is not None:
                project.manifest["cell_type"] = cell_type
            project.dirty = True

        return self.mutate(identity, revision, action)

    def edit_parameter_rows(self, identity, revision, edits, *, expected=None):
        def action(workspace):
            project = workspace.require_project()
            if expected is not None and expected.keys() != edits.keys():
                raise ValueError("逐样本参数的预检来源与修改项不一致。")
            validated = []
            for key, changes in edits.items():
                sample = self.sample(project, key)
                if expected is not None:
                    baseline = expected[key]
                    if not changes or baseline.keys() != changes.keys():
                        raise ValueError("逐样本参数的预检来源与修改项不一致。")
                    current = json.loads(json.dumps(sample_parameters(project, sample)))
                    for field, value in changes.items():
                        if field in current and current[field] not in (baseline[field], value):
                            raise ValueError(
                                f"{sample['name']} 的 {field} 已变更，请重新预检后再编辑。"
                            )
                    changes = {**current, **changes}
                validated.append((sample, validated_parameters(changes, self.plugins)))
            for _, values in validated:
                if values.pop("method_plugins", {}) != project.manifest["parameters"].get(
                    "method_plugins", {}
                ):
                    raise ValueError("逐样本参数须使用项目的提取方法。")
            if set(edits) == {sample["id"] for sample in project.samples}:
                from .project_batch import SHARED_FIELDS

                first = validated[0][1]
                shared_changed = expected is None or any(
                    field in changes for changes in edits.values() for field in SHARED_FIELDS
                )
                if shared_changed and all(
                    all(values[field] == first[field] for field in SHARED_FIELDS)
                    for _, values in validated
                ):
                    base = sample_parameters(project, None)
                    base.update({field: deepcopy(first[field]) for field in SHARED_FIELDS})
                    project.manifest.update(
                        parameters=validated_parameters(base, self.plugins), manual_parameters=True
                    )
            for sample, values in validated:
                sample.update(parameters=values, manual_parameters=True)
            project.dirty = True

        return self.mutate(identity, revision, action)

    @staticmethod
    def sample(project, sample_id):
        sample = next((s for s in project.samples if s["id"] == sample_id), None)
        if sample is None:
            raise ValueError("请选择当前项目中的样本。")
        return sample

    def parameters(self, identity, sample_id=None):
        with self.access(identity) as workspace:
            project = workspace.require_project()
            return sample_parameters(
                project, self.sample(project, sample_id) if sample_id else None
            )

    def clear_parameters(self, identity, revision, sample_id):
        def action(workspace):
            self.sample(workspace.project, sample_id)["parameters"] = None
            workspace.project.dirty = True

        return self.mutate(identity, revision, action)

    def raw_open(self, identity, revision, sample_id):
        with self.access(identity, operation="raw_open") as workspace:
            workspace.check(revision)
            project = workspace.require_project()
            sample = self.sample(project, sample_id)
            if sample.get("result_only"):
                raise ValueError("请先重新定位此样本的原始文件。")
            preview = RawPreviewService(self.storage).open(sample["storage"], sample["path"])
            # Keep only one raw source per workspace; native resources are bounded.
            workspace.raw = {"sample_id": sample_id, "preview": preview, "frames": {}}
            if (
                not sample.get("range_initialized")
                and sample["parameters"] is None
                and not project.manifest.get("manual_parameters")
            ):
                summary = preview.summary
                if summary.mz_min is not None and summary.mz_max is not None:
                    sample.update(
                        auto_mz_range=automatic_mz_range(summary.mz_min, summary.mz_max),
                        range_initialized=True,
                    )
                    project.dirty = True
            workspace.revision += 1
            return {
                "workspace": self.view(workspace),
                "value": {
                    "summary": asdict(preview.summary),
                    "parameters": sample_parameters(project, sample),
                },
            }

    def raw_identity(self, sample):
        from .storage import UNAVAILABLE_PATH

        path = self.storage.resolve_raw_file(sample["storage"], sample["path"])
        try:
            return file_identity(path)
        except (OSError, RuntimeError, ValueError):
            raise PermissionError(UNAVAILABLE_PATH) from None

    def scan_catalog(self, identity, sample_id, ms_level):
        with self.access(identity) as workspace:
            sample = self.sample(workspace.require_project(), sample_id)
            if not workspace.raw or workspace.raw["sample_id"] != sample_id:
                raise ValueError("请先打开当前样本。")
            preview = workspace.raw["preview"]
            if preview.open_identity != self.raw_identity(sample):
                raise ValueError("原始文件已改变，请重新打开。")
            frame = preview.total_ion_chromatogram(ms_level=ms_level)
            return {"indices": frame.scan_index.tolist(), "times": frame.rt_seconds.tolist()}

    def raw_frame(self, workspace, sample_id, kind, options):
        project = workspace.require_project()
        sample = self.sample(project, sample_id)
        if not workspace.raw or workspace.raw["sample_id"] != sample_id:
            raise ValueError("请先打开当前样本。")
        preview = workspace.raw["preview"]
        if (
            preview.open_identity != self.raw_identity(sample)
            or str(preview.path) != sample["path"]
        ):
            raise ValueError("原始文件已改变，请重新打开。")
        if kind == "single":
            frame, detail = preview.single_spectrum(options["scan_index"])
        else:
            detail = {}
            common = {"ms_level": options["ms_level"], "rt_range": options.get("rt_range")}
            if kind == "tic":
                frame = preview.total_ion_chromatogram(**common)
            elif kind == "eic":
                method = options.get("eic_method", "profile_window")
                parameters = sample_parameters(project, sample)
                if method == "configured":
                    method = parameters.get("eic_method", "assigned_centroid")
                detail = {
                    "eic_method": method,
                    "resolution": parameters["resolution"]
                    if method in {"assigned_centroid", "nearest_centroid"}
                    else None,
                }
                if method == "profile_window":
                    frame = preview.extracted_ion_chromatograms(
                        options["references"], ppm_tolerance=options["ppm"], **common
                    )
                else:
                    from scMM.file.io import align_frame

                    targets = np.unique(options["references"])
                    if not len(targets) or not np.isfinite(targets).all() or (targets <= 0).any():
                        raise ValueError("请选择有限且大于零的目标 m/z。")
                    values, scans = align_frame(
                        preview.experiment,
                        targets,
                        options["ppm"],
                        **common,
                        eic_method=method,
                        resolution_200=parameters["resolution"],
                    )
                    frame = pd.concat(
                        [
                            pd.DataFrame(
                                {
                                    "scan_index": scans.index,
                                    "rt_seconds": scans.rt.to_numpy(),
                                    "intensity": values[target].to_numpy(),
                                    "reference_mz": target,
                                }
                            )
                            for target in targets
                        ],
                        ignore_index=True,
                    )
            else:
                spectrum = {
                    "mz_range": options["mz_range"],
                    "normalize": options["normalize"],
                    **common,
                }
                frame = (
                    preview.binned_spectrum(bins=options["bins"], **spectrum)
                    if options["fast"]
                    else preview.summed_spectrum(
                        resolution_200=options["resolution"],
                        points_per_fwhm=options["points_per_fwhm"],
                        **spectrum,
                    )
                )
        workspace.raw["frames"][kind] = frame
        return frame, detail

    def raw_lockmass_qc(self, identity, revision, sample_id, **options):
        from plotly.subplots import make_subplots

        from scMM.file.lockmass import lockmass_qc

        if not _LOCKMASS_SLOT.acquire(blocking=False):
            raise ValueError("已有 Lock mass 质控任务正在计算。")
        try:
            with self.access(identity, operation="preview") as workspace:
                workspace.check(revision)
                project = workspace.require_project()
                sample = self.sample(project, sample_id)
                if not workspace.raw or workspace.raw["sample_id"] != sample_id:
                    raise ValueError("请先打开当前样本。")
                preview = workspace.raw["preview"]
                current = self.raw_identity(sample)
                if current != preview.open_identity or str(preview.path) != sample["path"]:
                    raise ValueError("原始文件已改变，请重新打开。")
                resolution = sample_parameters(project, sample)["resolution"]
                checked_revision = workspace.revision
                experiment = preview.experiment
            frames, locks = lockmass_qc(experiment, resolution=resolution, **options)
        finally:
            _LOCKMASS_SLOT.release()
        figure = make_subplots(
            rows=2,
            cols=2,
            specs=[[{"colspan": 2}, None], [{}, {}]],
            subplot_titles=(
                "MS1 mass drift",
                "MS1 frame coverage",
                "Paired estimated residuals",
            ),
        )
        for mass, points in locks.dropna(subset=["observed_ppm"]).groupby("mz"):
            figure.add_scattergl(
                x=points.rt_seconds,
                y=points.observed_ppm,
                mode="markers",
                name=f"m/z {mass:.6f}",
                row=1,
                col=1,
            )
        figure.add_scattergl(
            x=frames.rt_seconds,
            y=frames.shift_ppm,
            name="Estimated shift",
            mode="lines",
            row=1,
            col=1,
        )
        counts = frames.status.value_counts()
        figure.add_bar(x=counts.index, y=counts, name="Frames", row=2, col=1)
        pairs = locks.dropna(subset=["residual_ppm"])
        if not pairs.empty:
            edges = np.histogram_bin_edges(np.r_[pairs.observed_ppm, pairs.residual_ppm], bins=40)
            for key, title in (
                ("observed_ppm", "Observed"),
                ("residual_ppm", "Estimated residual"),
            ):
                values, _ = np.histogram(pairs[key], bins=edges)
                figure.add_bar(
                    x=(edges[1:] + edges[:-1]) / 2,
                    y=values,
                    name=title,
                    width=np.diff(edges),
                    opacity=0.64,
                    row=2,
                    col=2,
                )
        figure.update_xaxes(title="RT (s)", row=1, col=1)
        figure.update_yaxes(title="Mass error (ppm)", row=1, col=1)
        figure.update_yaxes(title="MS1 scans", row=2, col=1)
        figure.update_xaxes(title="Mass error (ppm)", row=2, col=2)
        figure.update_yaxes(title="Matched peaks", row=2, col=2)
        figure.update_layout(
            title="Lock mass quality control",
            barmode="overlay",
            height=620,
            meta={
                "scmm_chromatogram": False,
                "sample_id": sample_id,
                "input_identity": current,
                "parameters": {**options, "resolution": resolution},
                "export_tables": {
                    "frames": frames.to_csv(index=False),
                    "locks": locks.to_csv(index=False),
                },
            },
        )
        with self.access(identity) as workspace:
            workspace.check(checked_revision)
            sample = self.sample(workspace.require_project(), sample_id)
            if (
                not workspace.raw
                or workspace.raw.get("preview") is not preview
                or self.raw_identity(sample) != current
            ):
                raise ValueError("原始文件在检查期间改变。")
            return {"workspace": self.view(workspace), "value": figure_view(style_figure(figure))}

    def raw_plot(self, identity, sample_id, kind, options):
        with self.access(identity, operation="preview") as workspace:
            frame, detail = self.raw_frame(workspace, sample_id, kind, options)
            x = "mz" if "mz" in frame else "rt_seconds"
            figure = go.Figure()
            groups = (
                frame.groupby("reference_mz", sort=False)
                if "reference_mz" in frame
                else [("", frame)]
            )
            chrom_colors = ("#000000", "#c00000", "#0055aa", "#007a3d", "#b86814", "#6b2d8b")
            for idx, (name, group) in enumerate(groups):
                group = group.reset_index(drop=True)
                shown = _peak_preserving_downsample(group, 30000, "intensity")
                line_color = "#000000" if x == "mz" else chrom_colors[idx % len(chrom_colors)]
                figure.add_scattergl(
                    x=shown[x],
                    y=shown.intensity,
                    name=str(name) or kind.upper(),
                    mode="lines",
                    line={"color": line_color, "width": 1},
                )
            figure.update_layout(
                title={
                    "tic": "Total ion chromatogram (TIC)",
                    "eic": "Extracted ion chromatogram (EIC)",
                    "sum": "Summed spectrum",
                    "single": "Single-scan spectrum",
                }[kind],
                xaxis_title="m/z" if x == "mz" else "RT (s)",
                yaxis_title="Intensity",
                meta={
                    **({"scmm_spectrum": True} if x == "mz" else {"scmm_chromatogram": True}),
                    "parameters": {**options, **detail} if kind == "eic" else options,
                    "sample_id": sample_id,
                    "detail": detail,
                    "input_identity": workspace.raw["preview"].open_identity
                    if "preview" in workspace.raw
                    else {},
                    "export_tables": {"source": frame.to_csv(index=False)},
                },
            )
            return {
                "figure": figure_view(style_figure(figure)),
                "table": table_view(frame),
                "detail": detail,
            }

    def raw_diagnostic(self, identity, sample_id, revision, **options):
        from scMM.analysis.signal_diagnostics import diagnostic_figure, signal_diagnostics

        from .raw_diagnostics import diagnostic_input

        read_keys = {"signal", "references", "ppm", "ms_level", "rt_range"}
        with self.access(identity, operation="preview") as workspace:
            workspace.check(revision)
            sample = self.sample(workspace.require_project(), sample_id)
            if not workspace.raw or workspace.raw["sample_id"] != sample_id:
                raise ValueError("请先打开当前样本。")
            preview = workspace.raw["preview"]
            input_identity = self.raw_identity(sample)
            if input_identity != preview.open_identity or str(preview.path) != sample["path"]:
                raise ValueError("原始文件已改变，请重新打开。")
            revision = workspace.revision
            values, indices, times, channels = diagnostic_input(
                preview, **{key: options[key] for key in read_keys}
            )
        # Frozen, bounded numeric input; iterative work does not hold the workspace lock.
        result = signal_diagnostics(
            values, **{key: value for key, value in options.items() if key not in read_keys}
        )
        figure, frame = diagnostic_figure(
            result,
            indices,
            times,
            channels,
            provenance={
                "sample_id": sample_id,
                "input_identity": input_identity,
                "selection": {key: options[key] for key in read_keys},
            },
        )
        with self.access(identity) as workspace:
            workspace.check(revision)
            sample = self.sample(workspace.require_project(), sample_id)
            if (
                not workspace.raw
                or workspace.raw.get("preview") is not preview
                or self.raw_identity(sample) != input_identity
            ):
                raise ValueError("诊断期间原始输入已改变，请重新打开。")
            payload = {
                "figure": figure_view(style_figure(figure)),
                "table": table_view(frame),
                "request": {"sample_id": sample_id, **options},
            }
            workspace.project.views["raw_diagnostic"] = payload
            workspace.project.dirty = True
            workspace.revision += 1
            return {"workspace": self.view(workspace), "value": payload}

    def saved_raw_diagnostic(self, identity, sample_id):
        with self.access(identity) as workspace:
            self.sample(workspace.require_project(), sample_id)
            payload = workspace.project.views.get("raw_diagnostic")
            return (
                payload
                if payload and payload.get("request", {}).get("sample_id") == sample_id
                else None
            )

    def start_preview(
        self,
        identity,
        revision,
        sample_id,
        parameters,
        *,
        prepared_path=None,
        excluded=None,
        max_zero_frac=None,
    ):
        with self.access(identity, operation="preview") as workspace:
            workspace.check(revision)
            project = workspace.require_project()
            if workspace.preview_job and not workspace.preview_job["future"].done():
                raise ValueError("已有细胞预览正在运行。")
            sample = self.sample(project, sample_id)
            if not prepared_path and (not workspace.raw or workspace.raw["sample_id"] != sample_id):
                raise ValueError("请先打开当前样本。")
            if not prepared_path and (parameters is None or excluded or max_zero_frac is not None):
                raise ValueError("请提供预览参数或选择已生成的叠加谱。")
            values = (
                validated_parameters(parameters, self.plugins) if parameters is not None else None
            )
            selected = (
                project.samples
                if project.manifest["feature_strategy"] in {"shared", "list"}
                else [sample]
            )
            inputs = {s["path"]: self.raw_identity(s) for s in selected if not s.get("result_only")}
            if (
                not prepared_path
                and inputs.get(sample["path"]) != workspace.raw["preview"].open_identity
            ):
                raise ValueError("原始文件已改变，请重新打开。")
            request = {
                "project_folder": str(project.folder),
                "manifest": deepcopy(project.manifest),
                "sample_id": sample_id,
                "parameters": values,
                "roots": [(r.label, str(r.path)) for r in self.storage.roots],
                "inputs": inputs,
            }
            if prepared_path:
                from .web_projects import project_candidate

                candidate = project_candidate(project)
                initialize_ranges(candidate, RawPreviewService(self.storage))
                batch = preflight(candidate, self.storage, plugin_registry=self.plugins)
                for row in batch["samples"]:
                    row["input_identity"] = self.raw_identity(row)
                selected = next(row for row in batch["samples"] if row["id"] == sample_id)
                if values is not None:
                    selected["parameters"] = values
                values = {**selected["parameters"]}
                if max_zero_frac is not None:
                    values["max_zero_frac"] = max_zero_frac
                scope = sample_id if batch["feature_strategy"] == "independent" else ""
                spectra = prepared_profiles(candidate, batch, prepared_path, excluded or {})
                if scope not in spectra:
                    raise ValueError("当前样本没有准备好的特征。")
                filename = f"{scope}-spectrum.npz" if scope else "spectrum.npz"
                request.update(
                    manifest=deepcopy(candidate.manifest),
                    parameters=values,
                    prepared_profile=str(Path(prepared_path).with_name(filename)),
                    prepared_checksum=spectra[scope],
                    excluded=(excluded or {}).get(scope, []),
                )
            if project.manifest["feature_strategy"] == "list":
                request["mz_list"] = deepcopy(mz_lists.snapshot(project))
            if values.get("method_plugins"):
                request["extraction_plugins"] = selected_packages(values["method_plugins"])
            future, state_path = submit_preview(request)
            workspace.revision += 1
            workspace.preview_job = {
                "id": uuid4().hex,
                "future": future,
                "state_path": state_path,
                "revision": workspace.revision,
                "project_folder": project.folder,
                "sample_id": sample_id,
                "inputs": inputs,
            }
            return {
                "workspace": self.view(workspace),
                "value": self.preview_status_unlocked(workspace),
            }

    @staticmethod
    def preview_status_unlocked(workspace):
        job = workspace.preview_job
        if job is None:
            return None
        state = json.loads(job["state_path"].read_text(encoding="utf-8"))
        if job["state_path"].with_name("stop.requested").is_file() or job["future"].cancelled():
            state.update(
                status="stopped" if job["future"].done() else "stopping",
                message="预览已停止" if job["future"].done() else "正在等待预览计算到达停止点",
            )
        elif job["future"].done():
            state["status"] = "failed" if job["future"].exception() else "ready"
        return {**state, "id": job["id"], "revision": job["revision"]}

    def preview_status(self, identity):
        with self.access(identity) as workspace:
            return self.preview_status_unlocked(workspace)

    def stop_preview(self, identity, revision, job_id):
        with self.access(identity) as workspace:
            workspace.check(revision)
            project = workspace.require_project()
            job = workspace.preview_job
            if not job or job["id"] != job_id or job["project_folder"] != project.folder:
                raise ValueError("预览任务不属于当前项目。")
            stop_preview_job(job)
            return {
                "workspace": self.view(workspace),
                "value": self.preview_status_unlocked(workspace),
            }

    def collect_preview(self, identity, revision, job_id):
        with self.access(identity, operation="preview") as workspace:
            workspace.check(revision)
            job = workspace.preview_job
            project = workspace.require_project()
            if (
                not job
                or job["id"] != job_id
                or job["revision"] != revision
                or project.folder != job["project_folder"]
            ):
                raise ValueError("样本或参数已改变，旧预览不再适用，请重新预览。")
            if not job["future"].done():
                raise ValueError("预览尚未完成。")
            if job["state_path"].with_name("stop.requested").is_file() or job["future"].cancelled():
                raise ValueError("预览已停止，请重新运行。")
            result = job["future"].result()
            samples = {sample["path"]: sample for sample in project.samples}
            if any(
                path not in samples or self.raw_identity(samples[path]) != expected
                for path, expected in job["inputs"].items()
            ):
                raise ValueError("原始文件已改变，请重新预览。")
            detection = result["detection"]
            plot = cell_detection_figure(detection)
            plot.layout.meta.update(
                sample_id=job["sample_id"],
                preview_artifact=result["artifact"],
                input_identity=job["inputs"][self.sample(project, job["sample_id"])["path"]],
            )
            figure = figure_view(plot)
            for sample in project.samples:
                sample.update(result["ranges"].get(sample["id"], {}))
            self.sample(project, job["sample_id"])["preview"] = {
                "parameters": result["parameters"],
                "artifact": result["artifact"],
                "confirmed": False,
            }
            project.dirty = True
            workspace.revision += 1
            if workspace.raw and workspace.raw["sample_id"] == job["sample_id"]:
                workspace.raw["frames"]["cells"] = detection.traces
            workspace.preview_job = None
            return {
                "workspace": self.view(workspace),
                "value": {
                    "figure": figure,
                    "table": table_view(detection.traces),
                    "parameters": result["parameters"],
                    "reused": result["reused"],
                    "cell_count": detection.cell_count,
                    "metrics": result.get("metrics"),
                },
            }

    @staticmethod
    def require_snr(project):
        for sample in project.samples:
            if sample_parameters(project, sample)["extraction_method"] != "snr_v1":
                raise ValueError(
                    f"样本 {sample['name']} 保存了不受支持的提取参数；请在第二步重新设置并应用 SNR 参数。"
                )

    def extraction_preflight(self, identity, revision):
        from .web_projects import project_candidate

        with self.access(identity) as workspace:
            workspace.check(revision)
            candidate = project_candidate(workspace.require_project())
            self.require_snr(candidate)
            initialize_ranges(candidate, RawPreviewService(self.storage))
            return preflight(candidate, self.storage, plugin_registry=self.plugins)

    def extraction_batches(self, identity):
        with self.access(identity) as workspace:
            paths = tuple(batches(workspace.require_project()))
            with workspace.ai_lock:
                workspace.ai_batches = paths
            return [{"path": str(p), **read_batch(p)} for p in paths]

    def extraction_lists(self, identity, list_id=None):
        with self.access(identity) as workspace:
            project = workspace.require_project()
            if list_id is None:
                return mz_lists.catalog(project)
            record = mz_lists.resolve(project, list_id)
            return {**mz_lists.summary(record), "mz": record["mz"]}

    def upload_extraction_list(self, identity, revision, filename, name, content):
        with self.access(identity, operation="update") as workspace:
            workspace.check(revision)
            value = mz_lists.imported(workspace.require_project(), filename, name, content)
            workspace.revision += 1
            return {"workspace": self.view(workspace), "value": value}

    def set_feature_source(self, identity, revision, strategy, list_id):
        def action(workspace):
            project = workspace.require_project()
            if strategy == "list":
                mz_lists.resolve(project, list_id)
                project.manifest["feature_list_id"] = list_id
            project.manifest["feature_strategy"] = strategy
            project.dirty = True

        return self.mutate(identity, revision, action)

    def combine_extraction_lists(self, identity, revision, **options):
        with self.access(identity, operation="update") as workspace:
            workspace.check(revision)
            value = mz_lists.combine(workspace.require_project(), **options)
            workspace.revision += 1
            return {"workspace": self.view(workspace), "value": value}

    def extraction_spectrum(self, identity, revision, path, sample_id):
        from .extraction_spectra import describe_profile

        with self.access(identity) as workspace:
            workspace.check(revision)
            path = self.batch_path(workspace.require_project(), path)
            request = json.loads(path.with_name("request.json").read_text(encoding="utf-8"))
            value = describe_profile(path, read_batch(path), request, sample_id)
            return {"workspace": self.view(workspace), "value": value}

    def save_extraction_list(self, identity, revision, path, sample_id, name):
        from .extraction_spectra import batch_profile

        with self.access(identity, operation="update") as workspace:
            workspace.check(revision)
            project = workspace.require_project()
            path = self.batch_path(project, path)
            state = read_batch(path)
            _, _, targets, _, checksum = batch_profile(path, state, sample_id)
            if not len(targets) and sample_id is not None and state.get("spectrum_sha256"):
                sample_id = None
                _, _, targets, _, checksum = batch_profile(path, state, None)
            value = mz_lists.add(
                project,
                name,
                targets.tolist(),
                {
                    "type": "batch",
                    "batch": path.parent.name,
                    "sample": sample_id,
                    "spectrum_sha256": checksum,
                },
            )
            workspace.revision += 1
            return {"workspace": self.view(workspace), "value": value}

    @staticmethod
    def batch_path(project, path):
        match = next((p for p in batches(project) if str(p) == path), None)
        if match is None:
            raise ValueError("批次不属于当前项目。")
        return match

    def start_extraction(
        self,
        identity,
        revision,
        retry_path=None,
        *,
        prepare_only=False,
        prepared_path=None,
        excluded=None,
        max_zero_frac=None,
    ):
        from .web_projects import project_candidate

        with self.access(identity, operation="extract") as workspace:
            workspace.check(revision)
            candidate = project_candidate(workspace.require_project())
            self.require_snr(candidate)
            initialize_ranges(candidate, RawPreviewService(self.storage))
            if retry_path is not None:
                self.batch_path(candidate, retry_path)
            saved = False

            def save_inputs():
                nonlocal saved
                if not prepare_only:
                    self.store.save(candidate)
                    workspace.project = candidate
                    workspace.revision += 1
                    saved = True

            try:
                path = submit(
                    candidate,
                    self.storage,
                    retry_path=retry_path,
                    plugin_registry=self.plugins,
                    save_inputs=save_inputs,
                    **(
                        {
                            "prepare_only": prepare_only,
                            "prepared_path": prepared_path,
                            "excluded": excluded,
                            "max_zero_frac": max_zero_frac,
                        }
                        if prepare_only or prepared_path or excluded or max_zero_frac is not None
                        else {}
                    ),
                )
                with workspace.ai_lock:
                    workspace.ai_batches = (*workspace.ai_batches, path)
            except Exception as exc:
                if not saved and retry_path is None and isinstance(exc, ValueError):
                    raise
                from .workspace_state import WorkspaceError

                raise WorkspaceError(
                    f"输入配置已保存，但批次未启动：{exc}" if saved else f"批次未启动：{exc}",
                    code="extraction_not_started",
                ) from exc
            return {"workspace": self.view(workspace), "value": {"path": str(path)}}

    def stop_extraction(self, identity, revision, path):
        def action(workspace):
            stop_after_current(self.batch_path(workspace.project, path))

        return self.mutate(identity, revision, action)

    def recorded_cell_windows(self, identity, revision, sample_id, input_identity):
        from scMM.plot.raw import cell_window_records

        from .preview_cache import load_detection, reusable_preview
        from .projects import child_path

        with self.access(identity) as workspace:
            workspace.check(revision)
            project = workspace.require_project()
            sample = self.sample(project, sample_id)
            for path in batches(project):
                state = read_batch(path)
                row = next(
                    (
                        row
                        for row in state["samples"]
                        if row["id"] == sample_id
                        and row["status"] == "succeeded"
                        and row.get("detection_directory")
                    ),
                    None,
                )
                if row is None:
                    continue
                request = json.loads(path.with_name("request.json").read_text(encoding="utf-8"))
                if not any(
                    item["id"] == sample_id and item.get("input_identity") == input_identity
                    for item in request["samples"]
                ):
                    continue
                folder = child_path(path.parent, row["detection_directory"])
                return {
                    "sample_id": sample_id,
                    "batch_path": str(path),
                    "created_at": state["created_at"],
                    "cell_windows": cell_window_records(load_detection(folder / "data.h5ad")),
                }
            preview = sample.get("preview", {})
            if preview.get("artifact"):
                folder = child_path(project.folder, preview["artifact"])
                if (folder / "identity.json").is_file():
                    metadata = json.loads((folder / "identity.json").read_text(encoding="utf-8"))
                    if metadata.get("file") == input_identity:
                        output = reusable_preview(
                            project.folder,
                            {**sample, "parameters": preview["parameters"]},
                            mz_list=metadata.get("mz_list"),
                        )
                        if output:
                            return {
                                "sample_id": sample_id,
                                "preview_artifact": preview["artifact"],
                                "cell_windows": cell_window_records(load_detection(output)),
                            }
            return {"sample_id": sample_id, "cell_windows": []}

    def batch_signal(self, identity, revision, path, sample_id, *, show_tic=False):
        from .preview_cache import load_detection
        from .projects import child_path

        with self.access(identity) as workspace:
            workspace.check(revision)
            path = self.batch_path(workspace.require_project(), path)
            result = read_batch(path)
            row = next(
                (
                    row
                    for row in result["samples"]
                    if row["id"] == sample_id and row["status"] == "succeeded"
                ),
                None,
            )
            if row is None or not row.get("detection_directory"):
                raise ValueError("该提取产物没有完整检测信号，请使用新批次重新提取。")
            folder = child_path(path.parent, row["detection_directory"])
            detection = load_detection(folder / "data.h5ad")
            request = json.loads((path.parent / "request.json").read_text(encoding="utf-8"))
            source = next(item for item in request["samples"] if item["id"] == sample_id)
            parameters = {**source["parameters"]}
            if request.get("max_zero_override") is not None:
                parameters["max_zero_frac"] = request["max_zero_override"]
            figure = cell_detection_figure(detection, show_tic=show_tic)
            figure.update_layout(
                meta={
                    **figure.layout.meta,
                    "sample_id": sample_id,
                    "batch_path": str(path),
                    "parameters": parameters,
                    "input_identity": source.get("input_identity"),
                }
            )
            return {
                "workspace": self.view(workspace),
                "value": {
                    "figure": figure_view(figure),
                    "table": table_view(detection.traces),
                    "parameters": parameters,
                    "cell_count": detection.cell_count,
                },
            }

    def compare_extraction(self, identity, revision, path_a, path_b):
        from .batch_comparison import compare_batches

        with self.access(identity) as workspace:
            workspace.check(revision)
            project = workspace.require_project()
            result = compare_batches(
                self.batch_path(project, path_a), self.batch_path(project, path_b)
            )
            qc = result.pop("qc")
            figures = []
            for metric in ("total_intensity", "detected_features"):
                if qc.empty:
                    break
                figure = style_figure(
                    px.box(
                        qc,
                        x="sample_id",
                        y=metric,
                        color="comparison_batch",
                        points=False,
                        labels={
                            "sample_id": "Sample",
                            "comparison_batch": "Batch",
                            "total_intensity": "Total intensity",
                            "detected_features": "Detected features",
                        },
                    )
                )
                names = qc.drop_duplicates("sample_id")
                figure.update_xaxes(
                    tickmode="array",
                    tickvals=names.sample_id.tolist(),
                    ticktext=names.sample_name.tolist(),
                )
                figure.update_layout(meta={"export_tables": {"cells": qc.to_csv(index=False)}})
                figures.append(figure_view(figure))
            result["figures"] = figures
            result["export_tables"] = {
                "parameters": pd.DataFrame(result["parameters"]).to_csv(index=False),
                "samples": pd.DataFrame(result["samples"]).to_csv(index=False),
                "cells": qc.to_csv(index=False),
            }
            return result

    def review_extraction(self, identity, revision, path, ids, *, compare=False):
        from .web_projects import project_candidate, sync_metadata

        with self.access(identity, operation="review") as workspace:
            workspace.check(revision)
            project = workspace.require_project()
            path = self.batch_path(project, path)
            data = reviewed_dataset(path, ids)
            if compare:
                from scMM.analysis.quality import quality_metrics

                qc = quality_metrics(data)["cell"]
                figures = [
                    figure_view(style_figure(px.box(qc, x="sample", y=key, points=False)))
                    for key in ("total_intensity", "detected_features")
                ]
                return {
                    "workspace": self.view(workspace),
                    "value": {"figures": figures, "cells": data.n_obs, "features": data.n_vars},
                }
            candidate = project_candidate(project)
            from .data_views import replace_measurement

            replace_measurement(candidate, data, source=str(path), origin_kind="extraction")
            sync_metadata(candidate)
            candidate.saved_reports = {}
            candidate.views.pop("figures", None)
            candidate.dirty = True
            workspace.project = candidate
            workspace.revision += 1
            # Publish resets dataset identity before recording reviewed batches.
            self.publish_ai(workspace)
            with workspace.ai_lock:
                workspace.ai_reviewed.add(str(path))
            return {"workspace": self.view(workspace), "value": None}
