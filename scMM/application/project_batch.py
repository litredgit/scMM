"""Persistent sequential project extraction with sample-local failure handling."""
# ruff: noqa: RUF001

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import threading
import traceback
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import numpy as np
import pyopenms as oms

from scMM.file._dataset_loading import (
    DatasetState,
    _annotate_single_file_frames,
    _pick_common_targets,
    _raw_config,
)
from scMM.file._sequential import merge_objects
from scMM.file._spectrum import ORBITRAP_GRID_VERSION
from scMM.file.data import CyESIData
from scMM.file.io import align_frame, extract_peaks, load_single_file, validate_ms_file
from scMM.plugins._extraction import (
    extraction_kwargs,
    extraction_registry,
    normalize_selection,
    selected_packages,
)
from scMM.util.peak import filter_spectrum

from . import mz_lists
from .extraction_spectra import load_profile, save_profile, summed_profile
from .job_runner import JobRunner
from .naming import beijing_time
from .preview_cache import digest_file, file_identity, reusable_preview
from .processing import ProcessingParameters
from .projects import child_path, project_lock, sample_parameters, write_json
from .tasks import background_tasks_supported, utc_now

SHARED_FIELDS = (
    "mz_min",
    "mz_max",
    "resolution",
    "resample_points_per_fwhm",
    "ms_peak_snr_threshold",
)

ALIGNMENT_VERSION = "match_intensity_v2"

FEATURE_RANGE_FIELDS = ("mz_min", "mz_max")


def preflight(project, storage, *, plugin_registry=None):
    project.validate_samples()
    if not project.samples:
        raise ValueError("Add at least one raw sample")
    strategy = project.manifest["feature_strategy"]
    if strategy not in {"shared", "independent", "list"}:
        raise ValueError("Unknown feature strategy")
    fields = {"shared": SHARED_FIELDS, "list": FEATURE_RANGE_FIELDS}.get(strategy, ())
    base = ProcessingParameters(**sample_parameters(project, None))
    samples = []
    if plugin_registry is not None:
        base = replace(
            base, method_plugins=normalize_selection(base.method_plugins, plugin_registry)
        )
    for sample in project.samples:
        if sample.get("result_only"):
            raise ValueError("Result-only samples require raw-file relocation before extraction")
        path = storage.resolve_raw_file(sample["storage"], sample["path"])
        validate_ms_file(path)
        values = sample_parameters(project, sample)
        params = ProcessingParameters(**values)
        if plugin_registry is not None:
            params = replace(params, method_plugins=base.method_plugins)
        if any(getattr(base, key) != getattr(params, key) for key in fields):
            raise ValueError(f"Shared feature parameters differ for {sample['name']}")
        if samples and params.eic_method != samples[0]["parameters"]["eic_method"]:
            raise ValueError("同一提取批次的样本须使用相同的 EIC 定量方式。")
        samples.append(
            {
                **sample,
                "path": str(path),
                "parameters": params.to_dict(),
                "parameter_source": "sample" if sample.get("parameters") else "project",
            }
        )
    result = {
        "peak_algorithm": "valley_centroid_v1",
        "grid_algorithm": ORBITRAP_GRID_VERSION,
        "alignment_algorithm": ALIGNMENT_VERSION,
        "project_folder": str(project.folder),
        "samples": samples,
        "parameters": base.to_dict(),
        "feature_strategy": strategy,
        "feature_merge_ppm": project.manifest.get("feature_merge_ppm", 10.0),
    }
    if strategy == "list":
        target_list = mz_lists.snapshot(project)
        result["mz_list"] = target_list
        result["effective_targets"] = len(mz_lists.effective_masses(target_list, base))
    return result


def read_batch(path):
    path = Path(path)
    state = json.loads(path.read_text(encoding="utf-8"))
    if state["status"] in {"queued", "running"} and state.get("pid"):
        command = Path(f"/proc/{state['pid']}/cmdline")
        try:
            content = command.read_bytes()
            live = b"scMM.application.project_batch" in content and str(path).encode() in content
        except OSError:
            live = False
        if not live:
            # Read-only recovery: do not race a live writer with a state-file rewrite.
            state = {**state, "status": "interrupted", "message": "Worker no longer running"}
    if state["status"] in {"queued", "running"} and (path.parent / "stop.requested").is_file():
        state["stop_requested"] = True
    return state


def batches(project):
    root = child_path(project.folder, "processing")
    paths = [
        p
        for p in root.glob("*/state.json")
        if p.resolve().is_relative_to(root) and not p.parent.is_symlink()
    ]
    return sorted(
        paths,
        key=lambda p: json.loads(p.read_text(encoding="utf-8")).get("created_at", ""),
        reverse=True,
    )


def spectrum_input(request):
    fields = (*SHARED_FIELDS, "rt_range", "frame_range")
    return (
        request["feature_strategy"],
        request.get("mz_list"),
        request.get("grid_algorithm"),
        request.get("peak_algorithm"),
        [
            (sample["id"], sample["input_identity"], [sample["parameters"].get(k) for k in fields])
            for sample in request["samples"]
        ],
    )


def prepared_profiles(project, request, prepared_path, excluded):
    path = Path(prepared_path)
    if path not in batches(project):
        raise ValueError("叠加谱任务不属于当前项目。")
    state = read_batch(path)
    previous = json.loads(path.with_name("request.json").read_text(encoding="utf-8"))
    if not state.get("prepare_only") or state["status"] != "completed":
        raise ValueError("请先完成叠加谱准备。")
    if spectrum_input(previous) != spectrum_input(json.loads(json.dumps(request))):
        raise ValueError("合谱输入或寻峰参数已改变，请重新生成叠加谱。")
    independent = request["feature_strategy"] == "independent"
    spectra = {
        row["id"]: row["spectrum_sha256"] for row in state["samples"] if row.get("spectrum_sha256")
    }
    if not independent:
        spectra[""] = state.get("spectrum_sha256")
    selection_scopes = set(spectra) if independent else {""}
    if set(excluded) - selection_scopes:
        raise ValueError("所选特征不属于本次叠加谱。")
    for key, checksum in spectra.items():
        name = f"{key}-spectrum.npz" if key else "spectrum.npz"
        _, _, targets, _ = load_profile(child_path(path.parent, name), checksum)
        if key not in selection_scopes:
            continue
        removed = set(excluded.get(key, ()))
        if not removed <= set(targets) or len(removed) >= len(targets):
            raise ValueError("排除项必须属于当前谱，且每份清单至少保留一个特征。")
    return spectra


def submit(
    project,
    storage,
    *,
    retry_path=None,
    plugin_registry=None,
    prepare_only=False,
    prepared_path=None,
    excluded=None,
    max_zero_frac=None,
    save_inputs=None,
):
    if not background_tasks_supported():
        raise RuntimeError("Project extraction currently requires Linux")
    request = preflight(project, storage, plugin_registry=plugin_registry)
    selection = request["parameters"].get("method_plugins", {})
    normalize_selection(selection, plugin_registry)
    if selection:
        request["extraction_plugins"] = selected_packages(selection)
    from .identity import actor

    request["submitted_by"] = (actor.get() or {}).get("id")
    for sample in request["samples"]:
        sample["input_identity"] = file_identity(sample["path"])
    excluded = excluded or {}
    if (
        (prepare_only and (prepared_path or retry_path))
        or (prepared_path and retry_path)
        or (excluded and not prepared_path)
        or (prepare_only and max_zero_frac is not None)
    ):
        raise ValueError("请选择合谱、使用已审核的特征提取或重试其中一种操作。")
    request["prepare_only"] = prepare_only
    if prepared_path:
        request["prepared_spectra"] = prepared_profiles(project, request, prepared_path, excluded)
        request["feature_exclusions"] = excluded
    prior = None
    if retry_path is not None:
        retry_path = Path(retry_path).resolve(strict=True)
        if retry_path not in [p.resolve() for p in batches(project)]:
            raise ValueError("Retry batch does not belong to this project")
        prior = read_batch(retry_path)
        if prior["status"] in {"queued", "running"}:
            raise ValueError("Cannot retry an active batch")
        previous = json.loads(retry_path.with_name("request.json").read_text(encoding="utf-8"))
        if previous.get("prepare_only"):
            raise ValueError("请重新生成叠加谱。")
        if max_zero_frac is None:
            max_zero_frac = previous.get("max_zero_override")

        if any("input_identity" not in sample for sample in previous["samples"]):
            raise ValueError("Old batch has no frozen input identity; start a new batch")

        def scientific_request(value):
            return {
                "peak_algorithm": value.get("peak_algorithm"),
                "grid_algorithm": value.get("grid_algorithm"),
                "alignment_algorithm": value.get("alignment_algorithm"),
                "feature_strategy": value["feature_strategy"],
                "mz_list": value.get("mz_list"),
                "parameters": value["parameters"],
                "feature_merge_ppm": value["feature_merge_ppm"],
                "samples": [
                    {k: sample[k] for k in ("id", "path", "parameters", "input_identity")}
                    for sample in value["samples"]
                ],
            }

        # The override is a batch setting. The project parameters remain the retry baseline.
        if max_zero_frac != previous.get("max_zero_override") or json.dumps(
            scientific_request(previous), sort_keys=True
        ) != json.dumps(scientific_request(request), sort_keys=True):
            raise ValueError(
                "Retry requires unchanged input files and processing parameters; start a new batch"
            )
        if previous.get("prepared_spectra"):
            request["prepared_spectra"] = previous["prepared_spectra"]
            request["feature_exclusions"] = previous.get("feature_exclusions", {})
    if save_inputs is not None:
        if any(read_batch(path)["status"] in {"queued", "running"} for path in batches(project)):
            raise RuntimeError("当前项目已有运行中的提取批次。")
        save_inputs()
    with project_lock(project.folder, movable=True):
        if any(read_batch(path)["status"] in {"queued", "running"} for path in batches(project)):
            raise RuntimeError("This project already has an active extraction batch")
        folder = child_path(
            project.folder, f"processing/{beijing_time(compact=True)}_batch_{uuid4().hex[:8]}"
        )
        folder.mkdir()
        path = folder / "state.json"
        if prior is not None:
            request["initial_results"] = []
            for row in prior["samples"]:
                if row["status"] == "succeeded":
                    output = child_path(retry_path.parent, row["output"])
                    if not row.get("sha256") or digest_file(output) != row["sha256"]:
                        raise ValueError("Successful batch artifact changed; start a new batch")
                    shutil.copy2(output, folder / output.name)
                    if row.get("spectrum_sha256"):
                        name = f"{row['id']}-spectrum.npz"
                        profile = child_path(retry_path.parent, name)
                        if digest_file(profile) != row["spectrum_sha256"]:
                            raise ValueError("Sample spectrum artifact changed; start a new batch")
                        shutil.copy2(profile, folder / name)
                    if row.get("detection_directory"):
                        directory = Path(row["detection_directory"])
                        target = child_path(folder, directory)
                        target.mkdir()
                        for name in ("traces.csv", "detection.json"):
                            source = child_path(retry_path.parent, directory / name)
                            if source.is_file():
                                shutil.copy2(source, target / name)
                    request["initial_results"].append(row)
            targets = retry_path.with_name("shared_features.npy")
            if targets.exists():
                if (
                    not prior.get("shared_features_sha256")
                    or digest_file(targets) != prior["shared_features_sha256"]
                ):
                    raise ValueError("Shared feature artifact changed; start a new batch")
                shutil.copy2(targets, folder / "shared_features.npy")
                request["reuse_shared_features"] = True
            if prior.get("spectrum_sha256"):
                profile = child_path(retry_path.parent, "spectrum.npz")
                if digest_file(profile) != prior["spectrum_sha256"]:
                    raise ValueError("Batch spectrum artifact changed; start a new batch")
                shutil.copy2(profile, folder / profile.name)
                request["reused_spectrum_sha256"] = prior["spectrum_sha256"]
        if request.get("prepared_spectra"):
            source = Path(prepared_path or retry_path).parent
            for key, expected in request["prepared_spectra"].items():
                name = f"{key}-spectrum.npz" if key else "spectrum.npz"
                copied = child_path(folder, name)
                shutil.copy2(child_path(source, name), copied)
                if digest_file(copied) != expected:
                    raise ValueError("叠加谱产物已改变，请重新生成。")
        request["created_at"] = utc_now()
        request["max_zero_override"] = max_zero_frac
        write_json(folder / "request.json", request)
        write_json(
            path,
            {
                "status": "queued",
                "created_at": utc_now(),
                "pid": None,
                "message": "Waiting for worker",
                "prepare_only": prepare_only,
                "samples": [],
            },
        )
        source_root = str(Path(__file__).resolve().parents[2])
        python_path = os.pathsep.join(filter(None, (source_root, os.environ.get("PYTHONPATH"))))
        process = None
        try:
            with (folder / "worker.log").open("ab") as log:
                process = JobRunner.start(
                    "scMM.application.project_batch",
                    "--state",
                    path,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    cwd=source_root,
                    environment={"PYTHONPATH": python_path},
                )
            # Worker owns state after release; persist PID before allowing it to proceed.
            state = json.loads(path.read_text(encoding="utf-8"))
            write_json(path, {**state, "pid": process.pid})
            (folder / "start.ready").touch()
            threading.Thread(
                target=process.wait, daemon=True, name="scmm-project-worker-reaper"
            ).start()
        except Exception as exc:
            if process is not None:
                JobRunner.stop(process)
            write_json(
                path,
                {
                    "status": "failed",
                    "message": str(exc),
                    "samples": [],
                    "prepare_only": prepare_only,
                    "created_at": request["created_at"],
                },
            )
            raise
        return path


def stop_after_current(path):
    path = Path(path)
    if read_batch(path)["status"] not in {"queued", "running"}:
        raise ValueError("Batch is not running")
    (path.parent / "stop.requested").touch()


def run_batch(path):
    path = Path(path)
    request = json.loads((path.parent / "request.json").read_text(encoding="utf-8"))
    state = {
        "status": "running",
        "pid": os.getpid(),
        "created_at": request["created_at"],
        "message": "准备特征",
        "feature_strategy": request["feature_strategy"],
        "prepare_only": request.get("prepare_only", False),
        "grid_algorithm": request.get("grid_algorithm"),
        "alignment_algorithm": request.get("alignment_algorithm"),
        "started_at": utc_now(),
        "stage": "preparing",
        "samples": [
            {
                "id": sample["id"],
                "name": sample["name"],
                "status": "waiting",
                "parameter_source": sample.get("parameter_source"),
                "effective_parameters": {
                    k: sample["parameters"].get(k)
                    for k in (
                        "ref_mz",
                        "reference_mz",
                        "cell_snr",
                        "feature_snr_threshold",
                        "eic_method",
                    )
                },
            }
            for sample in request["samples"]
        ],
    }

    def check_inputs(selected=None):
        for sample in request["samples"]:
            if (
                (selected is None or selected["id"] == sample["id"])
                and "input_identity" in sample
                and file_identity(sample["path"]) != sample["input_identity"]
            ):
                raise ValueError("Input changed since submission; start a new batch")

    previous = {r["id"]: r for r in request.get("initial_results", [])}
    state["samples"] = [previous.get(row["id"], row) for row in state["samples"]]

    def report(message, *, stage=None, progress=None):
        state["message"] = message
        state["updated_at"] = utc_now()
        if stage is not None:
            state["stage"] = stage
        state["stage_progress"] = progress
        if state["status"] not in {"queued", "running"}:
            state["finished_at"] = state["updated_at"]
        write_json(path, state)

    report("准备共同特征", stage="preparing")
    try:
        check_inputs()
        targets = None
        base = ProcessingParameters(**request["parameters"])
        registry = extraction_registry(request.get("extraction_plugins"))
        method_kwargs = extraction_kwargs(base.method_plugins, registry)
        strategy = request["feature_strategy"]
        target_list = request["mz_list"] if strategy == "list" else None
        prepared = request.get("prepared_spectra", {})
        if target_list is not None:
            targets = mz_lists.effective_masses(target_list, base)
        if request.get("reuse_shared_features"):
            targets = np.load(path.parent / "shared_features.npy", allow_pickle=False)
        if "" in prepared:
            _, _, targets, _ = load_profile(path.with_name("spectrum.npz"), prepared[""])
            state["spectrum_sha256"] = prepared[""]
        elif request.get("reused_spectrum_sha256"):
            _, _, profile_targets, _ = load_profile(
                path.parent / "spectrum.npz", request["reused_spectrum_sha256"]
            )
            if not np.array_equal(profile_targets, targets):
                raise ValueError("Reused spectrum does not match shared targets")
            state["spectrum_sha256"] = request["reused_spectrum_sha256"]
            report("复用已验证共同特征与叠加谱", stage="shared")
        elif strategy != "independent":
            from .preview_cache import cached_shared_profile

            cached = (
                cached_shared_profile(
                    request.get("project_folder", path.parent.parent.parent), request
                )
                if strategy == "shared" and targets is None and not state["prepare_only"]
                else None
            )
            if cached is not None:
                grid, total, targets, contributors = cached
                report("复用已验证共同特征与叠加谱", stage="shared")
            else:
                contributors = []
                grid, total = None, None
                for i, sample in enumerate(request["samples"]):
                    if (path.parent / "stop.requested").exists():
                        state["status"] = "stopped"
                        report("Stopped before extraction")
                        return
                    try:
                        state["current_sample"] = sample["name"]
                        report(f"读取并合谱：{sample['name']}", stage="shared")
                        exp, _ = load_single_file(sample["path"])
                        mz, intensity = summed_profile(exp, base, sample["parameters"])
                        if state["prepare_only"]:
                            state["samples"][i]["spectrum_sha256"] = save_profile(
                                path.with_name(f"{sample['id']}-spectrum.npz"),
                                mz,
                                intensity,
                                np.empty(0, dtype=float),
                                [sample["id"]],
                            )
                        if grid is None:
                            grid, total = mz.copy(), intensity.astype(float)
                        else:
                            total += np.interp(grid, mz, intensity, left=0.0, right=0.0)
                        contributors.append(sample["id"])
                        del exp
                    except Exception as exc:
                        if state["samples"][i]["status"] != "succeeded":
                            state["samples"][i].update(status="failed", error=str(exc))
                    report(
                        f"已合谱 {i + 1}/{len(request['samples'])} 个样本",
                        stage="shared",
                        progress=(i + 1) / len(request["samples"]),
                    )
                if grid is None:
                    raise ValueError("No valid samples for shared features")
                if targets is None:
                    spectrum = oms.MSSpectrum()
                    spectrum.set_peaks((grid, total))
                    filtered = filter_spectrum(spectrum, snr_threshold=base.ms_peak_snr_threshold)
                    targets, _ = extract_peaks(filtered, resolution_200=base.resolution)
                    targets = targets[(targets >= base.mz_min) & (targets <= base.mz_max)]
                    if not len(targets):
                        raise ValueError("No shared features detected")
            check_inputs()
            state["spectrum_sha256"] = save_profile(
                path.parent / "spectrum.npz", grid, total, targets, contributors
            )
        check_inputs()
        if targets is not None:
            if not request.get("reuse_shared_features"):
                np.save(path.parent / "shared_features.npy", targets, allow_pickle=False)
            state["shared_features_sha256"] = digest_file(path.parent / "shared_features.npy")
        for i, sample in enumerate(request["samples"]):
            row = state["samples"][i]
            if row["status"] in {"failed", "succeeded"}:
                continue
            if (path.parent / "stop.requested").exists():
                state["status"] = "stopped"
                report("Stopped; completed samples retained")
                return
            row.update(status="running", started_at=utc_now(), stage="reading", progress=None)
            state["current_sample"] = sample["name"]
            report(f"读取样本：{sample['name']}", stage="reading")
            try:
                check_inputs(None if request["feature_strategy"] == "shared" else sample)
                params = ProcessingParameters(**sample["parameters"])
                if request.get("max_zero_override") is not None:
                    params = replace(params, max_zero_frac=request["max_zero_override"])
                sample_targets = targets
                detection_holder = {}

                def store_spectrum(mz, intensity, candidate_mz, sample_id=sample["id"], row=row):
                    row["spectrum_sha256"] = save_profile(
                        path.parent / f"{sample_id}-spectrum.npz",
                        mz,
                        intensity,
                        candidate_mz,
                        [sample_id],
                    )

                def capture(event, payload, holder=detection_holder):
                    if event == "find_cells":
                        from .raw_preview import detection_from_payload

                        holder["value"] = detection_from_payload(payload)

                def progress(value, message, name=sample["name"], row=row):
                    row.update(stage="extracting", progress=max(0.0, min(1.0, float(value))))
                    report(
                        f"{name}：提取细胞特征 {value:.0%}",
                        stage="extracting",
                        progress=row["progress"],
                    )

                if state["prepare_only"]:
                    if strategy == "independent":
                        exp, _ = load_single_file(sample["path"])
                        config = _raw_config(
                            params.ref_mz,
                            np.float64,
                            params.ppm_tol,
                            params.resolution,
                            params.resample_points_per_fwhm,
                            params.ms_peak_snr_threshold,
                            None,
                            3,
                            (params.mz_min, params.mz_max),
                            params.rt_range,
                            params.frame_range,
                        )
                        found = _pick_common_targets(
                            exp, config, dtype=np.float64, spectrum_hook=store_spectrum
                        )
                        del exp
                        if not len(found):
                            raise ValueError("未找到候选峰。")
                    check_inputs(sample)
                    row.update(status="prepared", stage="completed", progress=1.0)
                    report(
                        f"已准备 {i + 1}/{len(request['samples'])} 个样本", stage="sample_completed"
                    )
                    continue

                if prepared and strategy == "independent" and sample["id"] not in prepared:
                    raise ValueError("该样本没有准备好的叠加谱。")
                if sample["id"] in prepared:
                    row["spectrum_sha256"] = prepared[sample["id"]]
                    if strategy == "independent":
                        _, _, sample_targets, _ = load_profile(
                            path.with_name(f"{sample['id']}-spectrum.npz"), row["spectrum_sha256"]
                        )

                removed = request.get("feature_exclusions", {}).get(
                    sample["id"] if strategy == "independent" else "", []
                )
                cached = reusable_preview(
                    request.get("project_folder", path.parent.parent.parent),
                    {**sample, "parameters": params.to_dict()},
                    sample_targets,
                    mz_list=target_list["sha256"] if target_list else None,
                )
                if cached is not None and not prepared:
                    report(f"复用已验证预览：{sample['name']}", stage="reading")
                    obj = CyESIData.read_h5ad(cached)
                    from .preview_cache import load_detection

                    detection_holder["value"] = load_detection(cached)
                    row["reused_preview"] = True
                    if strategy == "independent" and not prepared:
                        exp, _ = load_single_file(sample["path"])
                        mz, intensity = summed_profile(exp, params, sample["parameters"])
                        store_spectrum(
                            mz,
                            intensity,
                            np.load(cached.with_name("targets.npy"), allow_pickle=False),
                        )
                        del exp
                elif sample_targets is None:
                    obj = CyESIData.load_from_file(
                        sample["path"],
                        params.ref_mz,
                        progress_callback=progress,
                        debug_hook=capture,
                        debug_full_baseline=False,
                        spectrum_hook=store_spectrum,
                        **params.load_kwargs(method_kwargs=method_kwargs),
                    )
                else:
                    exp, meta = load_single_file(sample["path"])
                    row.update(stage="aligning", progress=None)
                    report(f"扫描峰对齐：{sample['name']}", stage="aligning")
                    frame, obs, *reference_frames = align_frame(
                        exp,
                        sample_targets,
                        ppm=params.ppm_tol,
                        resolution_200=params.resolution,
                        rt_range=params.rt_range,
                        frame_range=params.frame_range,
                        reference=mz_lists.reference_alignment(params)
                        if target_list or prepared
                        else None,
                        eic_method=params.eic_method,
                    )
                    if removed:
                        frame = frame.drop(columns=removed)
                    _annotate_single_file_frames(obs, meta)
                    meta.update(ref_mz=params.ref_mz, mz_range=[params.mz_min, params.mz_max])
                    kwargs = params.load_kwargs(method_kwargs=method_kwargs)
                    for key in (
                        "mz_range",
                        "rt_range",
                        "frame_range",
                        "ppm_tol",
                        "eic_method",
                        "resolution",
                        "resample_points_per_fwhm",
                        "ms_peak_snr_threshold",
                    ):
                        kwargs.pop(key)
                    obj = CyESIData._from_raw_state(
                        DatasetState(
                            frame,
                            obs,
                            meta,
                            params.ref_mz,
                            reference_frame=reference_frames[0] if reference_frames else None,
                        ),
                        {
                            **kwargs,
                            "progress_callback": progress,
                            "debug_hook": capture,
                            "debug_full_baseline": False,
                        },
                    )
                    del exp, frame, obs
                check_inputs(None if request["feature_strategy"] == "shared" else sample)
                obj.file_meta.update(
                    eic_method=params.eic_method,
                    name=sample["name"],
                    source_file=sample["path"],
                    peak_algorithm="valley_centroid_v1",
                    grid_algorithm=request.get("grid_algorithm", ORBITRAP_GRID_VERSION),
                    alignment_algorithm=request.get("alignment_algorithm", ALIGNMENT_VERSION),
                    scan_selection={
                        "rt_seconds": params.rt_range,
                        "original_frames": params.frame_range,
                    },
                )
                identity = sample.get("input_identity") or file_identity(sample["path"])
                obj.file_meta["input_identity"] = identity
                obj.peak_meta["source_identity_json"] = json.dumps(identity, sort_keys=True)
                obj.feature_meta["extraction_detected_cells"] = (obj.data > 0).sum(axis=0)
                for key, value in {
                    "sample_id": sample["id"],
                    "sample": sample["name"],
                    "group": sample["group"],
                    "subject": sample["subject"],
                    "batch": sample["batch"],
                    "source_file": sample["path"],
                }.items():
                    obj.peak_meta[key] = value
                if not len(obj.data) or not len(obj.data.columns):
                    raise ValueError("No cells or features retained")
                output = path.parent / f"{sample['id']}.h5ad"
                row.update(stage="saving", progress=None)
                report(f"保存产物：{sample['name']}", stage="saving")
                obj.save_h5ad(output)
                detection = detection_holder.get("value")
                if detection is not None:
                    folder = path.parent / f"{sample['id']}-detection"
                    folder.mkdir(exist_ok=True)
                    detection.traces.to_csv(folder / "traces.csv", index=False)
                    write_json(
                        folder / "detection.json",
                        {
                            "reference_mz": detection.reference_mz,
                            "window_ranges": detection.window_ranges,
                            "cell_count": detection.cell_count,
                        },
                    )
                    row["detection_directory"] = folder.name
                row.update(
                    status="succeeded",
                    finished_at=utc_now(),
                    stage="completed",
                    progress=1.0,
                    output=output.name,
                    cells=len(obj.data),
                    features=len(obj.data.columns),
                    sha256=digest_file(output),
                )
            except Exception as exc:
                traceback.print_exc()
                row.update(status="failed", error=str(exc), finished_at=utc_now(), progress=None)
            report(f"已处理 {i + 1}/{len(request['samples'])} 个样本", stage="sample_completed")
        state["status"] = "completed"
        state["current_sample"] = ""
        if state["prepare_only"]:
            if any(row["status"] != "prepared" for row in state["samples"]):
                state["status"] = "failed"
            report(
                "叠加谱已生成" if state["status"] == "completed" else "部分样本合谱失败",
                stage="prepared",
            )
        else:
            report("处理结束，请审核样本后建立当前数据集", stage="review")
    except Exception as exc:
        traceback.print_exc()
        state["status"] = "failed"
        report(str(exc))


def reviewed_dataset(path, selected_ids):
    path = Path(path)
    state = read_batch(path)
    if state["status"] in {"queued", "running"}:
        raise ValueError("Wait until processing stops before review")
    rows = {r["id"]: r for r in state["samples"] if r["status"] == "succeeded"}
    if (
        not selected_ids
        or len(set(selected_ids)) != len(selected_ids)
        or set(selected_ids) - rows.keys()
    ):
        raise ValueError("Select successful samples exactly once")
    request = json.loads((path.parent / "request.json").read_text(encoding="utf-8"))
    methods = {
        item["parameters"].get("eic_method", ProcessingParameters.eic_method)
        for item in request["samples"]
        if item["id"] in selected_ids
    }
    if len(methods) > 1:
        raise ValueError("纳入同一数据集的样本须使用相同的 EIC 定量方式。")
    objects = [
        CyESIData.read_h5ad(child_path(path.parent, rows[key]["output"])) for key in selected_ids
    ]
    ppm = request["feature_merge_ppm"] if request["feature_strategy"] == "independent" else 0.0
    result = merge_objects(CyESIData, objects, ppm).to_anndata()
    result.uns["project_batch"] = {
        "source": str(path),
        "included_samples": list(selected_ids),
        "request_json": json.dumps(request),
    }
    return result


if __name__ == "__main__":
    import time

    parser = argparse.ArgumentParser()
    parser.add_argument("--state", required=True)
    args = parser.parse_args()
    state_path = Path(args.state)
    deadline = time.monotonic() + 30
    while not (state_path.parent / "start.ready").exists():
        if time.monotonic() > deadline:
            raise TimeoutError("Worker start gate timeout")
        time.sleep(0.05)
    try:
        run_batch(state_path)
    except Exception as exc:
        traceback.print_exc()
        write_json(
            state_path,
            {
                "status": "failed",
                "pid": os.getpid(),
                "created_at": utc_now(),
                "message": f"Worker startup failed: {exc}",
                "samples": [],
            },
        )
