"""Stable-cell linked spectra. Matrix bars and measured profile sources stay explicit."""

# ruff: noqa: RUF001
import json
from copy import deepcopy

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from scipy import sparse

from scMM.plot.raw import _peak_preserving_downsample
from scMM.util.observations import observation_kind

from .preview_cache import digest_file, file_identity, reusable_preview
from .projects import child_path
from .raw_preview import RawPreviewService
from .web_support import figure_view


def cell_spectra(
    manager,
    identity,
    revision,
    *,
    cells,
    source="matrix",
    normalization="raw",
    mirror=False,
    average=False,
    measurement="",
    layer="",
    batch_path="",
    sample_id="",
    preview_artifact="",
    apex_scan=None,
):
    with manager.access(identity) as workspace:
        workspace.check(revision)
        project = workspace.require_project()
        token = project.workspace.token
        artifact = None
        frozen_file = None
        if batch_path or preview_artifact:
            from anndata import read_h5ad

            if apex_scan is None or not sample_id:
                raise ValueError("请选择该样本的细胞窗口。")
            if batch_path:
                from .project_batch import read_batch

                path = manager.batch_path(project, batch_path)
                row = next(
                    (
                        row
                        for row in read_batch(path)["samples"]
                        if row["id"] == sample_id and row["status"] == "succeeded"
                    ),
                    None,
                )
                if row is None:
                    raise ValueError("该样本没有可读取的批次结果。")
                artifact = child_path(path.parent, row["output"])
                if digest_file(artifact) != row.get("sha256"):
                    raise ValueError("样本产物已改变。")
            else:
                sample = manager.sample(project, sample_id)
                preview = sample.get("preview", {})
                if preview.get("artifact") != preview_artifact:
                    raise ValueError("细胞预览已改变，请重新读取窗口。")
                folder = child_path(project.folder, preview_artifact)
                metadata = json.loads((folder / "identity.json").read_text(encoding="utf-8"))
                artifact = reusable_preview(
                    project.folder,
                    {**sample, "parameters": preview["parameters"]},
                    mz_list=metadata.get("mz_list"),
                )
                if artifact is None:
                    raise ValueError("预览产物已失效。")
                frozen_file = metadata["file"]
            data = read_h5ad(artifact, backed="r")
            try:
                matches = (
                    data.obs_names[data.obs["cell_apex_scan"].eq(apex_scan)]
                    if "cell_apex_scan" in data.obs
                    else []
                )
                if len(matches) != 1:
                    raise ValueError("所选峰顶无法唯一定位到该样本的细胞。")
                cells = [str(matches[0])]
                selected_data = data[cells, :].to_memory()
            finally:
                data.file.close()
            data = selected_data
        elif measurement:
            from .annotation_sources import feature_source

            data, _ = feature_source(project, measurement)
        else:
            data = project.workspace.require_data()
        unit = observation_kind(data)
        if unit == "sample" and source != "matrix":
            raise ValueError("普通样本矩阵可查看当前特征谱；原始窗口和峰顶谱仅适用于已提取细胞。")
        snapshots = []
        for cell in cells:
            if cell not in data.obs_names:
                raise ValueError("所选细胞已失效，请重新选择。")
            row = data.obs.loc[cell]
            if source == "matrix":
                view = data[cell, :]
                values = view.layers[layer] if layer and layer != "X" else view.X
                values = (
                    values.toarray().ravel()
                    if sparse.issparse(values)
                    else np.asarray(values).ravel()
                )
                mz = pd.to_numeric(data.var.get("mz", data.var_names), errors="coerce").to_numpy(
                    dtype=float
                )
                if not np.isfinite(mz).all():
                    raise ValueError("当前矩阵缺少有效 m/z，无法绘制质谱。")
                snapshots.append(
                    (
                        cell,
                        pd.DataFrame({"mz": mz, "intensity": values}),
                        {"source": "matrix", "dataset_token": list(token)},
                    )
                )
            else:
                keys = [
                    "cell_apex_scan",
                    "cell_start_scan",
                    "cell_stop_scan",
                ]
                if any(key not in row or pd.isna(row[key]) for key in keys):
                    raise ValueError("该细胞没有可追溯的原始扫描窗口，可选择当前矩阵特征谱。")
                source_file = (
                    row.get("source_identity_json")
                    if frozen_file is None
                    else json.dumps(frozen_file)
                )
                if not isinstance(source_file, str):
                    raise ValueError("该细胞没有可用的原始文件身份。")
                sample_key = sample_id or row.get("sample_id")
                if pd.isna(sample_key) or not str(sample_key).strip():
                    raise ValueError("该细胞没有可用的样本标识。")
                sample = deepcopy(manager.sample(project, str(sample_key)))
                snapshots.append(
                    (
                        cell,
                        {**{key: row[key] for key in keys}, "source_identity_json": source_file},
                        sample,
                    )
                )
    # Never retain the workspace lock while opening/reading an entire raw file.
    figure, tables, provenance, raw_max = go.Figure(), {}, [], 0.0
    trace_colors = ("#000000", "#c00000")
    for index, (cell, record, sample) in enumerate(snapshots):
        if source == "matrix":
            frame, detail = record, sample
        else:
            preview = RawPreviewService(manager.storage).open(sample["storage"], sample["path"])
            expected = json.loads(record["source_identity_json"])
            if preview.open_identity != expected:
                raise ValueError("原始文件身份已改变，请重新提取后查看原始谱。")
            if source == "apex":
                frame, detail = preview.single_spectrum(int(record["cell_apex_scan"]))
            else:
                first, last = int(record["cell_start_scan"]), int(record["cell_stop_scan"])
                # Use the source's measured mass extent instead of an experimental default.
                mz_range = (preview.summary.mz_min, preview.summary.mz_max)
                frame = preview.summed_spectrum(
                    mz_range=mz_range, scan_range=(first, last), normalize=average
                )
                detail = {
                    "scan_start": first,
                    "scan_stop": last,
                    "average": average,
                    "mz_range": mz_range,
                }
            if file_identity(preview.path) != expected:
                raise ValueError("原始文件在读取时发生改变。")
            detail.update(source=source, identity=expected)
        original = frame.copy()
        values = frame.intensity.to_numpy(dtype=float)
        finite = np.abs(values[np.isfinite(values)])
        peak = float(finite.max(initial=0))
        raw_max = max(raw_max, peak)
        denominator = (
            peak
            if normalization == "max"
            else float(finite.sum())
            if normalization == "tic"
            else 1.0
        )
        display = values / denominator if denominator > 0 else values.copy()
        if mirror and index == 1:
            display = -display
        shown = frame.assign(intensity=display)
        shown = _peak_preserving_downsample(shown, 30000, "intensity", absolute=True)
        line_style = {"color": trace_colors[index % len(trace_colors)], "width": 1}
        if source == "matrix":
            x = np.column_stack([shown.mz, shown.mz, np.full(len(shown), np.nan)]).ravel()
            y = np.column_stack(
                [np.zeros(len(shown)), shown.intensity, np.full(len(shown), np.nan)]
            ).ravel()
            figure.add_scatter(x=x, y=y, mode="lines", name=cell, line=line_style)
        else:
            figure.add_scatter(
                x=shown.mz, y=shown.intensity, mode="lines", name=cell, line=line_style
            )
        tables[f"{index + 1}_source.csv"] = original.to_csv(index=False)
        tables[f"{index + 1}_display.csv"] = frame.assign(intensity=display).to_csv(index=False)
        provenance.append({"cell": cell, **detail})
    figure.update_traces(
        hovertemplate="m/z=%{x:.4f}<br>Intensity=%{y:.1e}<extra>%{fullData.name}</extra>"
    )
    figure.update_layout(
        title="Sample feature spectra" if unit == "sample" else "Cell mass spectra",
        xaxis_title="m/z",
        yaxis={
            "title": "Intensity" if normalization == "raw" else "Normalized intensity",
            "tickformat": ".1e",
            "hoverformat": ".1e",
        },
        meta={
            "scmm_spectrum": True,
            "relative_intensity_allowed": normalization == "raw",
            **({"nl_value": raw_max} if raw_max > 0 else {}),
            "observation_kind": unit,
            "provenance": provenance,
            "parameters": {
                "cells": cells,
                "source": source,
                "normalization": normalization,
                "mirror": mirror,
                "average": average,
            },
            "export_tables": tables,
        },
    )
    with manager.access(identity) as workspace:
        workspace.check(revision)
        if workspace.require_project().workspace.token != token:
            raise ValueError("数据已改变，请重新选择细胞。")
        snapshot = manager.view(workspace)
    return {"workspace": snapshot, "value": figure_view(figure)}
