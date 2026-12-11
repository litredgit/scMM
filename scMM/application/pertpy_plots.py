"""Prepare bounded Pertpy inputs and collect numeric results from an offline worker."""
# ruff: noqa: RUF001

import json
import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from scMM.analysis.exploration import matrix

from .job_runner import JobRunner

_SLOT = BoundedSemaphore(1)


def _run(is_composition, groups, values, strata, *, project_root=None, **options):
    executable = shutil.which("uv")
    local_uv = Path.home() / ".local/bin/uv"
    if executable is None and local_uv.is_file() and os.access(local_uv, os.X_OK):
        executable = str(local_uv)
    if executable is None:
        raise ValueError("服务器需要 uv 及已准备好的 Pertpy 1.5.1 独立环境。")
    if not _SLOT.acquire(blocking=False):
        raise ValueError("已有 Pertpy 分析在运行。")
    try:
        requirement = "pertpy[jax]==1.5.1" if is_composition else "pertpy==1.5.1"
        with TemporaryDirectory(prefix="scmm-pertpy-") as folder:
            root = Path(folder)
            np.savez(
                root / "input.npz",
                groups=np.asarray(groups, dtype=str),
                matrix=values,
                strata=np.asarray(strata, dtype=str),
            )
            (root / "options.json").write_text(
                json.dumps(options, allow_nan=False), encoding="utf-8"
            )
            env = {
                **os.environ,
                **({"SCMM_PROJECT_ROOT": str(project_root)} if project_root else {}),
                "UV_TORCH_BACKEND": "cpu",
                "JAX_PLATFORMS": "cpu",
                "OMP_NUM_THREADS": "1",
                "OPENBLAS_NUM_THREADS": "1",
                "MKL_NUM_THREADS": "1",
            }
            process = subprocess.Popen(
                [
                    executable,
                    "run",
                    "--offline",
                    "--no-project",
                    "--no-python-downloads",
                    "--python",
                    "3.13",
                    "--with",
                    requirement,
                    "python",
                    str(Path(__file__).with_name("_pertpy_worker.py")),
                    folder,
                ],
                text=True,
                encoding="utf-8",
                errors="replace",
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                start_new_session=os.name == "posix",
            )
            try:
                try:
                    _, error = process.communicate(timeout=120)
                except subprocess.TimeoutExpired as exc:
                    if not JobRunner.stop(process):
                        raise RuntimeError("Pertpy 工作进程停止失败。") from exc
                    raise ValueError("Pertpy 超过 120 秒计算上限。") from exc
                except BaseException:
                    JobRunner.stop(process)
                    raise
                if process.returncode:
                    if (
                        "No solution found" in error
                        or "No interpreter" in error
                        or "not found in cache" in error
                        or "cache is empty" in error
                    ):
                        raise ValueError("Pertpy 独立环境尚未备齐，请管理员准备依赖。")
                    lines = [line.strip() for line in error.splitlines() if line.strip()]
                    detail = lines[-1][-300:] if lines and "ValueError:" in lines[-1] else ""
                    raise ValueError(
                        f"Pertpy 未返回有效结果：{detail}"
                        if detail
                        else "Pertpy 未返回有效结果，请检查输入、条件数量和参考组。"
                    )
            finally:
                for stream in (process.stdout, process.stderr):
                    if stream is not None:
                        stream.close()
            tables = {}
            for file in root.glob("*.json"):
                if file.name == "options.json":
                    continue
                payload = json.loads(file.read_text(encoding="utf-8"))
                tables[file.stem] = pd.DataFrame(
                    payload["data"],
                    index=[str(item) for item in payload["index"]],
                    columns=[str(item) for item in payload["columns"]],
                )
            if (root / "coordinates.npy").exists():
                tables["coordinates"] = pd.DataFrame(
                    np.load(root / "coordinates.npy", allow_pickle=False)
                )
            if not tables:
                raise ValueError("Pertpy 未返回结果表。")
            return tables
    finally:
        _SLOT.release()


def pertpy_figure(
    data,
    *,
    condition,
    task,
    group_names,
    control,
    layer=None,
    replicate_key=None,
    subgroup_key=None,
    mode="CentroidSpace",
    seed=42,
    reference=None,
    project_root=None,
):
    if task == "space" and mode not in {"CentroidSpace", "PseudobulkSpace", "DistanceSpace"}:
        raise ValueError("条件空间模式须为 CentroidSpace、PseudobulkSpace 或 DistanceSpace。")
    if task == "latent" and mode not in {"PCA", "UMAP", "LDA"}:
        raise ValueError("扰动特征空间模式须为 PCA、UMAP 或 LDA。")
    used_replicate = replicate_key if task in {"composition", "latent"} else None
    used_subgroup = subgroup_key if task == "composition" else None
    required = [key for key in (condition, used_replicate, used_subgroup) if key]
    if any(key not in data.obs for key in required) or control not in group_names:
        raise ValueError("请选择有效条件、观察列及对照。")
    labels = data.obs[condition].astype("string")
    selected = labels.isin(group_names).to_numpy()
    if labels[selected].nunique() != len(group_names) or len(set(group_names)) != len(group_names):
        raise ValueError("所选条件须存在且不重复。")
    if selected.sum() * data.n_vars > 2_000_000 or selected.sum() > 10000:
        raise ValueError("输入超过 Pertpy 运算上限，请选择较少的特征或观测。")
    groups = labels[selected].to_numpy()
    order = [control, *[label for label in group_names if label != control]]
    settings = dict(task=task, conditions=order, control=control, seed=seed)
    if task == "composition":
        if (
            not replicate_key
            or not subgroup_key
            or data.obs.loc[selected, [replicate_key, subgroup_key]].isna().any().any()
        ):
            raise ValueError("组成分析需要完整的独立重复列及亚群标签。")
        obs = data.obs.loc[selected]
        if (obs.groupby(replicate_key, observed=True)[condition].nunique() != 1).any():
            raise ValueError("scCODA 需要每个独立重复属于一个条件。")
        counts = pd.crosstab([obs[replicate_key], obs[condition]], obs[subgroup_key])
        groups = counts.index.get_level_values(1).astype(str)
        if len(counts.columns) < 2 or pd.Series(groups).value_counts().min() < 2:
            raise ValueError("至少需要两个亚群及每条件两个独立重复。")
        if len(counts.columns) > 30:
            raise ValueError("scCODA 最多支持 30 个亚群。")
        tables = _run(
            True,
            groups,
            counts.to_numpy(),
            [],
            project_root=project_root,
            **settings,
            subgroups=list(counts.columns.astype(str)),
            reference=reference,
            fdr=0.05,
            warmup=500,
            draws=1000,
        )
        fractions = counts.div(counts.sum(axis=1), axis=0)
        tables.update(counts=counts, fractions=fractions)
        figure = go.Figure()
        for name in fractions:
            figure.add_box(x=groups, y=fractions[name], name=str(name), boxpoints="all")
        figure.update_layout(boxmode="group", yaxis_title="Replicate proportion")
    else:
        values = matrix(data[selected], layer)
        if not np.isfinite(values).all():
            raise ValueError("扰动分析需要有限强度。")
        strata = ["All observations"] * len(values)
        if used_replicate and task == "latent":
            series = data.obs.loc[selected, used_replicate]
            if series.isna().any():
                raise ValueError("匹配对照列必须完整。")
            strata = series.astype(str).tolist()
            if any(not group.eq(control).any() for _, group in pd.Series(groups).groupby(strata)):
                raise ValueError("各匹配层均须包含对照。")
        tables = _run(
            False,
            groups,
            values,
            strata,
            project_root=project_root,
            **settings,
            var_names=list(data.var_names.astype(str)),
            method=mode,
            center=True,
            scale=False,
            statistic="mean",
            metric="mean_pairwise",
            cell_metric="euclidean",
            bootstrap=0,
            permutations=0,
            dimensions=2,
            umap_neighbors=15,
            min_dist=0.3,
        )
        if task == "distance":
            distances = tables["distances"]
            figure = go.Figure(
                go.Heatmap(
                    x=distances.columns,
                    y=distances.index,
                    z=distances,
                    colorscale="Viridis",
                    colorbar=dict(title="Distance"),
                )
            )
        else:
            coordinates = (
                tables["coordinates"] if task == "latent" else tables["condition_coordinates"]
            )
            if len(coordinates) != (len(values) if task == "latent" else len(group_names)):
                raise ValueError("Pertpy 返回坐标行数与分析单位不一致。")
            if len(coordinates.columns) == 1:
                coordinates[1] = 0.0
            if not np.isfinite(coordinates.to_numpy()).all():
                raise ValueError("Pertpy 返回非有限坐标。")
            names = data.obs_names[selected] if task == "latent" else order
            categories = groups if task == "latent" else order
            figure = go.Figure()
            for label in order:
                keep = np.asarray(categories) == label
                figure.add_scatter(
                    x=coordinates.iloc[keep, 0],
                    y=coordinates.iloc[keep, 1],
                    text=np.asarray(names)[keep],
                    name=label,
                    mode="markers",
                    hovertemplate="%{text}<extra>%{fullData.name}</extra>",
                )
            if task == "latent":
                coordinates.index = pd.Index(names, name="observation_id")
            figure.update_xaxes(title="Component 1")
            figure.update_yaxes(title="Component 2")
    return figure.update_layout(
        title={
            "space": "Perturbation space",
            "distance": "Perturbation distances",
            "latent": "Control-relative cell space",
            "composition": "Cell subgroup composition",
        }[task],
        meta={
            "observation_dependencies": required,
            "pertpy_version": "1.5.1",
            "export_tables": {name: table.to_csv() for name, table in tables.items()},
        },
    )
