"""Figures and source tables for inspecting existing analysis inputs."""
# ruff: noqa: RUF001

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from scipy import stats
from sklearn.metrics import adjusted_rand_score, silhouette_samples

from .clustering import cluster_matrix
from .exploration import matrix


def loadings(data, *, embedding, x_component=1, y_component=None, top=12, label_key=None):
    field = f"{embedding}_loadings"
    if embedding not in data.obsm or field not in data.varm:
        raise ValueError("所选嵌入没有可用的特征载荷。")
    coefficients = np.asarray(data.varm[field], dtype=float)
    axes = [x_component] if y_component is None else [x_component, y_component]
    if len(set(axes)) != len(axes) or min(axes) < 1 or max(axes) > coefficients.shape[1]:
        raise ValueError("请选择有效且不同的载荷分量。")
    names = [f"PC{i + 1}" for i in range(coefficients.shape[1])]
    data_table = pd.DataFrame(coefficients, columns=names)
    data_table.insert(0, "feature_id", data.var_names)
    if label_key and label_key not in data.var:
        raise ValueError("所选特征标签列已失效。")
    labels = (
        data.var[label_key].astype("string").fillna("").tolist() if label_key else data.var_names
    )
    data_table.insert(
        1,
        "label",
        [label or feature for label, feature in zip(labels, data.var_names, strict=True)],
    )
    columns = [names[number - 1] for number in axes]
    values = data_table[columns].to_numpy()
    valid = np.isfinite(values).all(axis=1)
    eligible = data_table.loc[valid].copy()
    ranked = eligible.assign(magnitude=np.linalg.norm(values[valid], axis=1)).nlargest(
        top, "magnitude"
    )
    if y_component is None:
        figure = go.Figure(
            go.Bar(
                x=ranked[columns[0]],
                y=ranked.feature_id,
                orientation="h",
                text=ranked.label,
                customdata=ranked.label,
                hovertemplate="%{customdata}<br>Loading: %{x:.5g}<extra></extra>",
            )
        )
        figure.update_xaxes(title=columns[0])
        figure.update_yaxes(title="Feature ID", autorange="reversed")
    else:
        figure = go.Figure(
            go.Scatter(
                x=eligible[columns[0]],
                y=eligible[columns[1]],
                customdata=eligible.feature_id,
                mode="markers+text",
                text=eligible.label.where(eligible.index.isin(ranked.index), ""),
                textposition="top center",
                hovertemplate="%{customdata}<br>X: %{x:.5g}<br>Y: %{y:.5g}<extra></extra>",
            )
        )
        figure.update_xaxes(title=columns[0])
        figure.update_yaxes(title=columns[1])
    variance = data.uns.get(f"{embedding}_params", {}).get("explained_variance_ratio", [])
    return figure.update_layout(
        title="Feature loadings",
        meta={
            "export_tables": {
                "loadings": data_table.to_csv(index=False),
                "components": pd.DataFrame(
                    {"component": names[: len(variance)], "variance_fraction": variance}
                ).to_csv(index=False),
            }
        },
    )


def group_comparison(
    data,
    *,
    features,
    group_key,
    groups,
    control=None,
    layer=None,
    detection_layer=None,
    replicate_key=None,
    kind="bubble",
    confidence=0.95,
):
    from scMM.util.intensity import intensity_states

    if (
        group_key not in data.obs
        or len(set(groups)) != len(groups)
        or len(set(features)) != len(features)
    ):
        raise ValueError("请选择有效的分组列、分组和稳定特征。")
    if not set(features) <= set(data.var_names):
        raise ValueError("部分特征已失效。")
    labels = data.obs[group_key].astype("string")
    matching = labels.isin(groups).to_numpy()
    view = data[matching, features]
    values = pd.DataFrame(matrix(view, layer), columns=features)
    values.replace([np.inf, -np.inf], np.nan, inplace=True)
    group_series = pd.Series(labels.to_numpy()[matching], index=values.index, name="group")
    by = values.groupby(group_series, sort=False)
    means = by.mean().reindex(groups)
    counts = by.count().reindex(groups, fill_value=0)
    if (counts.sum(axis=1) == 0).any():
        raise ValueError("部分分组没有有效观测。")
    if kind == "bubble":
        if intensity_states(data).get(detection_layer or "X") != "raw":
            raise ValueError("请选择有原始强度来源记录的检出层。")
        raw = matrix(view, detection_layer)
        detected = pd.DataFrame(np.where(np.isfinite(raw), raw > 0, np.nan), columns=features)
        fractions = detected.groupby(group_series, sort=False).mean().reindex(groups)
        report = means.stack().rename("mean").to_frame().join(fractions.stack().rename("detected"))
        report.index.names = ["group", "feature"]
        report = report.reset_index()
        shown = report.dropna()
        figure = go.Figure(
            go.Scatter(
                x=shown.group,
                y=shown.feature,
                mode="markers",
                marker=dict(
                    size=shown.detected,
                    sizemode="area",
                    sizeref=2 / 32**2,
                    color=shown["mean"],
                    colorscale="Viridis",
                    showscale=True,
                    colorbar=dict(title="Mean intensity"),
                ),
                customdata=shown[["mean", "detected"]],
                hovertemplate="%{x} · %{y}<br>Mean: %{customdata[0]:.5g}<br>Detected: %{customdata[1]:.1%}<extra></extra>",
            )
        )
        title = "Group intensity and detection"
        export_units = pd.concat(
            [
                pd.Series(view.obs_names, index=values.index, name="observation_id"),
                group_series,
                values,
            ],
            axis=1,
        )
    else:
        if control not in groups:
            raise ValueError("请选择所比较分组中的一个作为对照。")
        if replicate_key:
            if replicate_key not in view.obs or view.obs[replicate_key].isna().any():
                raise ValueError("重复单位列须存在且完整。")
            rep_series = pd.Series(
                view.obs[replicate_key].astype(str).to_numpy(),
                index=values.index,
                name="replicate",
            )
            if (group_series.groupby(rep_series).nunique() > 1).any():
                raise ValueError("同一重复跨组，请使用适合配对或重复测量的分析。")
            grouped_values = values.groupby([group_series, rep_series], sort=False).mean()
            unit_groups = grouped_values.index.get_level_values(0)
            export_units = pd.concat(
                [
                    pd.Series(
                        grouped_values.index.get_level_values(0),
                        index=grouped_values.index,
                        name="group",
                    ),
                    pd.Series(
                        grouped_values.index.get_level_values(1),
                        index=grouped_values.index,
                        name="replicate",
                    ),
                    grouped_values,
                ],
                axis=1,
            ).reset_index(drop=True)
            values_for_test = grouped_values.reset_index(drop=True)
            by = values_for_test.groupby(unit_groups.to_numpy(), sort=False)
        else:
            export_units = pd.concat(
                [
                    pd.Series(view.obs_names, index=values.index, name="observation_id"),
                    group_series,
                    values,
                ],
                axis=1,
            )
            by = values.groupby(group_series, sort=False)
        records = []
        for group in groups:
            if group == control:
                continue
            for feature in features:
                a = by.get_group(group)[feature].dropna().to_numpy(dtype=float)
                b = by.get_group(control)[feature].dropna().to_numpy(dtype=float)
                change = lower = upper = np.nan
                if len(a) >= 2 and len(b) >= 2:
                    change = float(a.mean() - b.mean())
                    va, vb = a.var(ddof=1) / len(a), b.var(ddof=1) / len(b)
                    if va + vb > 0:
                        df = (va + vb) ** 2 / (va**2 / (len(a) - 1) + vb**2 / (len(b) - 1))
                        margin = stats.t.ppf((1 + confidence) / 2, df) * np.sqrt(va + vb)
                        lower, upper = change - margin, change + margin
                records.append((group, feature, len(a), len(b), change, lower, upper))
        report = pd.DataFrame(
            records, columns=["group", "feature", "n", "control_n", "difference", "lower", "upper"]
        )
        figure = go.Figure()
        for group, block in report.groupby("group", sort=False):
            figure.add_scatter(
                x=block.difference,
                y=block.feature,
                mode="markers",
                name=group,
                error_x=dict(
                    type="data",
                    symmetric=False,
                    array=block.upper - block.difference,
                    arrayminus=block.difference - block.lower,
                ),
            )
        figure.add_vline(x=0, line_dash="dot")
        figure.update_xaxes(title="Mean difference vs. control")
        title = f"Welch intervals vs. {control}"
    if set(features) & {"observation_id", "group", "replicate"}:
        export_units.columns = [
            *export_units.columns[: -len(features)],
            *(f"feature:{feature}" for feature in features),
        ]
    return figure.update_layout(
        title=title,
        yaxis_title="Feature ID",
        meta={
            "observation_dependencies": [group_key, *([replicate_key] if replicate_key else [])],
            "notes": [
                "每个独立重复先求均值。"
                if replicate_key and kind == "forest"
                else "按观测描述。细胞数量不能证明生物学重复。"
            ],
            "export_tables": {
                "comparison": report.to_csv(index=False),
                "analysis_units": export_units.to_csv(index=False),
            },
        },
    )


def _cluster_metrics(values, labels):
    used = labels != "-1"
    count = len(set(labels[used]))
    scores = np.full(len(labels), np.nan)
    if 2 <= count < used.sum():
        scores[used] = silhouette_samples(values[used], labels[used])
    return {
        "coverage": float(used.mean()),
        "clusters": count,
        "silhouette": float(np.mean(scores[used])) if np.isfinite(scores).any() else np.nan,
    }, scores


def clustering_diagnostics(
    data,
    *,
    cluster_key,
    representation="X",
    reference=None,
    view="profile",
    seed=42,
    method=None,
    fit_options=None,
    parameter=None,
    candidates=(),
    repeats=0,
    refit=None,
):
    if cluster_key not in data.obs:
        raise ValueError("请选择一个已有聚类标签列。")
    if representation != "X" and representation not in data.obsm:
        raise ValueError("所选输入表示已失效。")
    size = data.shape if representation == "X" else data.obsm[representation].shape
    fit_count = len(candidates) if view == "scan" else (repeats if view == "stability" else 0)
    if size[0] > 4000 or size[0] * size[1] > 2_000_000 or fit_count > 12:
        raise ValueError("聚类诊断限 4000 个观测、200 万个输入值及 12 次拟合。")
    values = matrix(data) if representation == "X" else np.asarray(data.obsm[representation])
    valid = data.obs[cluster_key].notna().to_numpy() & np.isfinite(values).all(axis=1)
    values = values[valid]
    labels = data.obs.loc[valid, cluster_key].astype(str).to_numpy()
    if len(labels) < 2:
        raise ValueError("聚类诊断至少需要两个有效观测。")
    base, scores = _cluster_metrics(values, labels)
    cells = pd.DataFrame(
        {"observation_id": data.obs_names[valid], "cluster": labels, "silhouette": scores}
    )
    counts = cells.groupby("cluster", sort=False).silhouette.agg(
        cells="size", mean_silhouette="mean"
    )
    tables = {"observations": cells.to_csv(index=False), "clusters": counts.to_csv()}
    if view == "reference":
        if not reference or reference not in data.obs:
            raise ValueError("请选择参考标签列。")
        rows = (
            cells[["cluster"]]
            .assign(reference=data.obs.loc[valid, reference].astype("string").to_numpy())
            .dropna()
        )
        if rows.empty:
            raise ValueError("没有同时包含聚类与参考标签的有效观测。")
        counts = pd.crosstab(rows.cluster, rows.reference)
        proportions = counts.div(counts.sum(axis=1), axis=0)
        display = proportions.iloc[:40, :40]
        figure = go.Figure(
            go.Heatmap(
                x=display.columns,
                y=display.index,
                z=display,
                zmin=0,
                zmax=1,
                colorbar=dict(title="Fraction"),
            )
        )
        tables["reference_counts"] = counts.to_csv()
        tables["reference_fractions"] = proportions.to_csv()
    elif view in {"scan", "stability"}:
        figure, extra = (refit or _cluster_refits)(
            values, cells, method, fit_options or {}, parameter, candidates, repeats, seed, view
        )
        tables.update(extra)
    else:
        figure = make_subplots(rows=2, cols=1, shared_xaxes=True)
        figure.add_trace(go.Bar(x=counts.index, y=counts.cells, name="Size"), row=1, col=1)
        figure.add_trace(
            go.Box(x=cells.cluster, y=cells.silhouette, name="Silhouette"), row=2, col=1
        )
        figure.update_yaxes(title="Observation count", row=1, col=1)
        figure.update_yaxes(title="Silhouette", range=[-1, 1], row=2, col=1)
    return figure.update_layout(
        title={
            "profile": "Cluster profile",
            "reference": "Reference composition",
            "scan": "Clustering parameter comparison",
            "stability": "Clustering stability",
        }[view],
        meta={
            **({"embedding": representation} if representation != "X" else {}),
            "observation_dependencies": [cluster_key, *([reference] if reference else [])],
            "notes": [f"分析 {len(labels)} 项，归簇比例 {base['coverage']:.1%}。"],
            "export_tables": tables,
        },
    )


def _cluster_refits(values, cells, method, options, parameter, candidates, repeats, seed, view):
    if not method:
        raise ValueError("该标签未记录可复用的聚类方法。")
    available = {
        "kmeans": {"n_clusters"},
        "hierarchical": {"n_clusters"},
        "dbscan": {"eps", "min_samples"},
        "leiden": {"n_neighbors", "resolution"},
        "louvain": {"n_neighbors", "resolution"},
    }
    if view == "scan" and (
        parameter not in available.get(method, ()) or len(set(candidates)) != len(candidates)
    ):
        raise ValueError("请选择当前聚类方法使用的参数，并输入不同的候选值。")
    rng = np.random.default_rng(seed)
    original = cells.cluster.to_numpy()
    observation_ids = cells.observation_id.to_numpy()
    records, assignments, recovery = [], [], []
    runs = candidates if view == "scan" else list(range(1, repeats + 1))
    if not runs:
        raise ValueError("请提供待比较参数值或重抽样次数。")
    for value in runs:
        rows = np.arange(len(values))
        kwargs = dict(options)
        if view == "scan":
            if parameter in {"n_clusters", "n_neighbors", "min_samples"} and value != int(value):
                raise ValueError("所选聚类参数必须使用整数。")
            kwargs[parameter] = (
                int(value) if parameter in {"n_clusters", "n_neighbors", "min_samples"} else value
            )
        else:
            rows = np.sort(rng.choice(len(values), max(2, int(0.8 * len(values))), replace=False))
        try:
            predicted, _ = cluster_matrix(values[rows], method, **kwargs)
        except ValueError as exc:
            records.append({"value": value, "error": str(exc)})
            continue
        predicted = predicted.astype(str)
        metrics, _ = _cluster_metrics(values[rows], predicted)
        previous = original[rows]
        jointly_clustered = (previous != "-1") & (predicted != "-1")
        ari = (
            adjusted_rand_score(previous[jointly_clustered], predicted[jointly_clustered])
            if jointly_clustered.sum() >= 2
            else np.nan
        )
        records.append(
            {
                "value": value,
                **metrics,
                "ari": ari,
                "joint_coverage": jointly_clustered.mean(),
                "error": "",
            }
        )
        if view == "scan":
            assignments.extend(
                zip([value] * len(rows), observation_ids[rows], predicted, strict=True)
            )
        else:
            for label in sorted(set(previous) - {"-1"}):
                members = previous == label
                jaccard = max(
                    (
                        np.count_nonzero(members & (predicted == group))
                        / np.count_nonzero(members | (predicted == group))
                        for group in set(predicted) - {"-1"}
                    ),
                    default=0.0,
                )
                recovery.append((value, label, jaccard))
    report = pd.DataFrame(records)
    figure = go.Figure()
    for metric in (
        ("ari", "coverage", "silhouette") if view == "scan" else ("ari", "joint_coverage")
    ):
        if metric in report:
            figure.add_scatter(x=report.value, y=report[metric], name=metric, mode="lines+markers")
    figure.update_xaxes(title=parameter if view == "scan" else "Resample")
    tables = {"comparison": report.to_csv(index=False)}
    if view == "scan":
        tables["assignments"] = pd.DataFrame(
            assignments, columns=["value", "observation_id", "cluster"]
        ).to_csv(index=False)
    else:
        tables["recovery"] = pd.DataFrame(
            recovery, columns=["resample", "cluster", "jaccard"]
        ).to_csv(index=False)
    return figure, tables
