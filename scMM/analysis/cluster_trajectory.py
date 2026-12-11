"""Rooted cluster trees and projection of cells onto inferred branch segments."""
# ruff: noqa: RUF001

import networkx as nx
import numpy as np
import pandas as pd
from scipy.spatial.distance import pdist


def infer_branches(data, embedding, cluster_key, root, *, dimensions=2, max_edge=0):
    if embedding not in data.obsm or cluster_key not in data.obs:
        raise ValueError("请选择当前有效的嵌入及聚类。")
    coordinates = np.asarray(data.obsm[embedding], dtype=float)[:, :dimensions]
    if coordinates.shape[1] < 2:
        raise ValueError("簇轨迹至少需要二维嵌入。")
    clusters = data.obs[cluster_key].astype("string")
    keep = (
        clusters.notna().to_numpy()
        & (clusters.fillna("") != "-1").to_numpy()
        & np.isfinite(coordinates).all(axis=1)
    )
    rows = np.flatnonzero(keep)
    x = coordinates[rows]
    codes, names = pd.factorize(clusters.iloc[rows], sort=True)
    if len(names) > 100 or len(rows) > 30000:
        raise ValueError("簇轨迹最多支持 100 个簇及 30000 个观测。")
    if len(names) < 2 or root not in names:
        raise ValueError("轨迹推断需要至少两个有效聚类和一个有效根聚类。")
    centers = np.stack([np.median(x[codes == i], axis=0) for i in range(len(names))])
    i, j = np.triu_indices(len(names), 1)
    graph = nx.Graph()
    graph.add_nodes_from(range(len(names)))
    graph.add_weighted_edges_from(
        (int(a), int(b), float(d))
        for a, b, d in zip(i, j, pdist(centers), strict=True)
        if max_edge == 0 or d <= max_edge
    )
    tree = nx.minimum_spanning_tree(graph)
    origin = names.get_loc(root)
    oriented = nx.bfs_tree(tree, origin, sort_neighbors=sorted)
    if not oriented.number_of_edges():
        raise ValueError("根聚类没有可连接的边。请调整最大连接距离。")
    distance = nx.single_source_dijkstra_path_length(tree, origin)
    length_total = max(distance.values())
    if length_total <= 0:
        raise ValueError("有效聚类中心重合，无法推断轨迹。")

    paths = {}
    group = {}
    next_label = 1
    junctions = [node for node in oriented if oriented.out_degree(node) > 1]
    for parent, child in oriented.edges():
        if parent != origin and oriented.out_degree(parent) == 1:
            label = group[parent]
        elif parent == origin and oriented.out_degree(origin) == 1 and junctions:
            label = "Trunk"
        else:
            label = f"Branch {next_label}"
            next_label += 1
        group[child] = label
        paths.setdefault(label, []).append((parent, child))

    residual = np.full(len(rows), np.inf)
    time = np.full(len(rows), np.nan)
    labels = np.full(len(rows), "", dtype=object)
    for label, edges in paths.items():
        for parent, child in edges:
            candidates = np.flatnonzero((codes == parent) | (codes == child))
            direction = centers[child] - centers[parent]
            length = np.linalg.norm(direction)
            delta = x[candidates] - centers[parent]
            fraction = (
                np.clip(delta @ direction / length**2, 0, 1) if length else np.zeros(len(delta))
            )
            error = np.linalg.norm(delta - fraction[:, None] * direction, axis=1)
            better = error < residual[candidates]
            chosen = candidates[better]
            residual[chosen], labels[chosen] = error[better], label
            time[chosen] = (distance[parent] + length * fraction[better]) / length_total
    return {
        "embedding": embedding,
        "cluster_key": cluster_key,
        "root": str(root),
        "max_edge": float(max_edge),
        "dimensions": int(dimensions),
        "centers": centers,
        "node_labels": names.to_numpy(dtype=str),
        "root_index": int(origin),
        "junctions": np.asarray(junctions, dtype=int),
        "paths": {label: np.asarray(edges, dtype=int) for label, edges in paths.items()},
        "cells": pd.DataFrame(
            {"branch": pd.Categorical(np.where(labels != "", labels, None)), "pseudotime": time},
            index=data.obs_names[rows],
        ),
    }


def trajectory_figure(data, *, embedding, cluster_key, root, max_edge=0, anchors=()):
    import plotly.graph_objects as go

    result = infer_branches(data, embedding, cluster_key, root, max_edge=max_edge)
    coordinates = pd.DataFrame(
        np.asarray(data.obsm[embedding])[:, :2], index=data.obs_names, columns=["x", "y"]
    )
    cells = coordinates.join(result["cells"])
    figure = go.Figure(
        go.Scattergl(
            x=cells.x,
            y=cells.y,
            text=cells.index,
            mode="markers",
            name="Observations",
            marker=dict(
                color=cells.pseudotime,
                showscale=True,
                colorscale="Viridis",
                colorbar=dict(title="Projected pseudotime"),
            ),
            customdata=cells.branch.astype("string").fillna("Unassigned"),
            hovertemplate="%{text}<br>Branch: %{customdata}<extra></extra>",
        )
    )
    edges = []
    for branch, path in result["paths"].items():
        x, y = [], []
        for start, stop in path:
            points = result["centers"][[start, stop]]
            x.extend([*points[:, 0], None])
            y.extend([*points[:, 1], None])
            edges.append((branch, result["node_labels"][start], result["node_labels"][stop]))
        figure.add_scatter(x=x, y=y, mode="lines", name=branch)
    centers = result["centers"]
    figure.add_scatter(
        x=centers[:, 0],
        y=centers[:, 1],
        name="Cluster medians",
        text=result["node_labels"],
        mode="markers+text",
        textposition="top center",
        marker=dict(symbol=["star" if key == root else "diamond" for key in result["node_labels"]]),
    )
    anchors = list(anchors)
    if anchors:
        if (
            len(anchors) < 2
            or len(set(anchors)) != len(anchors)
            or not set(anchors) <= set(coordinates.index)
        ):
            raise ValueError("手绘路径需要至少两个不同且仍有效的观测编号。")
        selected = coordinates.loc[anchors]
        if not np.isfinite(selected.to_numpy()).all():
            raise ValueError("手绘路径的观测须包含有限坐标。")
        figure.add_scatter(
            x=selected.x,
            y=selected.y,
            text=selected.index,
            mode="lines+markers",
            name="Manual path",
            line=dict(dash="dash"),
        )
    return figure.update_layout(
        title="Rooted cluster trajectory",
        xaxis_title="Component 1",
        yaxis_title="Component 2",
        meta={
            "embedding": embedding,
            "observation_dependencies": [cluster_key],
            "notes": [
                "按二维嵌入中的聚类中心定向。与根簇断连的观测保留为空，手绘路径作为独立图层。"
            ],
            "export_tables": {
                "observations": cells.to_csv(index_label="observation_id"),
                "branches": pd.DataFrame(edges, columns=["branch", "start", "stop"]).to_csv(
                    index=False
                ),
                "manual_path": coordinates.loc[anchors].to_csv(index_label="observation_id"),
            },
        },
    )
