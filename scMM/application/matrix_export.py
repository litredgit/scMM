"""Cell rows and a single class column for MetaboAnalyst matrix downloads."""
# ruff: noqa: RUF001

import numpy as np
import pandas as pd
from scipy import sparse


def matrix_csv(data, *, features=None, group_key="group", labels=None, preview=None, stream=False):
    if labels is None:
        if group_key not in data.obs or data.obs[group_key].isna().any():
            raise ValueError("矩阵导出需要完整的 group 分组，请先补齐样本关联和分组。")
        labels = data.obs[group_key]
    labels = pd.Series(list(labels), index=data.obs_names)
    if labels.isna().any() or labels.astype(str).str.strip().eq("").any():
        raise ValueError("矩阵导出不允许空 group 分组或标签。")
    labels = labels.astype(str)
    block = data if features is None else data[:, features]
    if not block.obs_names.is_unique or not block.var_names.is_unique:
        raise ValueError("细胞和特征标识必须唯一。")
    if any(str(name) in {"Sample", "Label"} for name in block.var_names):
        raise ValueError("特征标识不能与 Sample 或 Label 表头重名。")
    if preview:
        rows, columns = preview_indices(block, preview)
        block = block[rows, columns]
        labels = labels.iloc[rows]

    def chunks():
        # The workspace publishes new matrices by replacement. Keep this revision's
        # axes and values alive until the response finishes, without holding its lock.
        size = max(1, min(1024, 200_000 // max(1, block.n_vars)))
        for start in range(0, max(1, block.n_obs), size):
            section = slice(start, start + size)
            frame = block[section].to_df()
            frame.insert(0, "Label", labels.iloc[section].to_numpy())
            frame.index = frame.index.rename("Sample")
            yield frame.to_csv(header=start == 0).encode("utf-8")

    return chunks() if stream else b"".join(chunks())


def export_matrix(project, source, *, batch_path=None):
    """Select the complete measured root or the active processed matrix."""
    if batch_path is not None:
        if source != "extracted":
            raise ValueError("只有提取矩阵可指定处理批次。")
        from .project_batch import batches, read_batch, reviewed_dataset

        path = next((p for p in batches(project) if str(p) == batch_path), None)
        if path is None:
            raise ValueError("批次不属于当前项目。")
        state = read_batch(path)
        if state["status"] in {"queued", "running"}:
            raise ValueError("请等待所选批次停止后再下载提取矩阵。")
        ids = [row["id"] for row in state["samples"] if row["status"] == "succeeded"]
        if not ids:
            raise ValueError("所选批次没有成功样本可下载。")
        return reviewed_dataset(path, ids)
    if source == "current":
        return project.workspace.require_data()
    if source != "extracted":
        raise ValueError("未知矩阵来源。")
    state = project.ion_state
    if state is not None:
        branch = state["branches"][state["active_branch_id"]]
        view = state["views"][branch["view_id"]]
        root = state["roots"].get(view["root_id"])
        data = None if root is None else root["data"]
    else:
        data = project.workspace._original
    if data is None or "project_batch" not in data.uns:
        raise ValueError("没有可用的审核后提取原始矩阵，请先完成提取审核并建立当前数据集。")
    return data


def export_samples(project, data):
    """Resolve labels by stable sample identity without changing scientific metadata."""
    if "sample" not in data.obs or data.obs["sample"].isna().any():
        raise ValueError("缺少样本名，请先完成样本关联。")
    names = {s["id"]: s["name"] for s in project.samples}
    keys = data.obs["sample_id"] if "sample_id" in data.obs else data.obs["sample"]
    if keys.isna().any() or keys.astype(str).str.strip().eq("").any():
        raise ValueError("缺少样本关联，请先完成样本关联。")
    keys = keys.astype(str)
    samples = []
    for key in keys.unique():
        selected = keys.eq(key)
        values = data.obs.loc[selected, "sample"].astype(str).unique()
        if len(values) != 1 or not values[0].strip():
            raise ValueError("样本关联有歧义，请先完成样本关联。")
        name = names.get(key, values[0])
        samples.append({"id": key, "name": name, "label": name, "cells": int(selected.sum())})
    return keys, samples


def labeled_matrix(project, data, overrides, *, preview=None, stream=False):
    keys, samples = export_samples(project, data)
    labels = {s["id"]: s["label"] for s in samples}
    if set(overrides) - labels.keys():
        raise ValueError("标签包含当前矩阵以外的样本。")
    if any(not value.strip() for value in overrides.values()):
        raise ValueError("CSV 标签不能为空。")
    labels.update(overrides)
    return matrix_csv(data, labels=keys.map(labels), preview=preview, stream=stream)


def preview_indices(data, preview):
    """Rank the full exported matrix before subsetting rows for display."""
    column_totals = np.zeros(data.n_vars)
    row_totals = np.zeros(data.n_obs)
    for values, start, stop in data.chunked_X(512):
        if sparse.issparse(values):
            block = values.copy()
            block.data[np.isnan(block.data)] = 0
            columns = block.sum(axis=0, dtype=np.float64)
            rows = block.sum(axis=1, dtype=np.float64)
        else:
            columns = np.nansum(values, axis=0, dtype=np.float64)
            rows = np.nansum(values, axis=1, dtype=np.float64)
        column_totals += np.asarray(columns).ravel()
        row_totals[start:stop] = np.asarray(rows).ravel()
    masses = pd.to_numeric(
        data.var.get("mz", pd.Series(np.nan, index=data.var_names)), errors="coerce"
    )
    mz = masses.fillna(np.inf).to_numpy()
    index = np.arange(data.n_vars)
    strongest = np.lexsort((index, mz, -column_totals))[:20]
    columns = strongest[np.lexsort((strongest, mz[strongest]))]
    count = min(20, data.n_obs)
    if preview == "strongest":
        rows = np.argsort(-row_totals, kind="stable")[:count]
    elif preview == "random" and count < data.n_obs:
        rows = np.sort(np.random.default_rng(0).choice(data.n_obs, count, replace=False))
    else:
        rows = np.arange(count)
    return rows, columns
