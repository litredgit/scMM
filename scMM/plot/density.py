"""Density traces in the coordinates used for statistical analysis."""

import numpy as np
import plotly.graph_objects as go
from plotly.colors import sample_colorscale
from scipy.ndimage import gaussian_filter


def density_traces(x, y, *, style, bins, bandwidth=1.2, levels=8, cutoff=0.07, filled=True):
    if style == "contour":
        counts, xe, ye = np.histogram2d(x, y, bins=bins)
        smoothed = gaussian_filter(counts, bandwidth, mode="constant")
        maximum = float(smoothed.max())
        minimum = cutoff * maximum
        return [
            go.Contour(
                x=(xe[1:] + xe[:-1]) / 2,
                y=(ye[1:] + ye[:-1]) / 2,
                z=np.where(minimum <= smoothed.T, smoothed.T, np.nan),
                colorscale="Viridis",
                contours=dict(
                    start=minimum,
                    end=maximum,
                    size=(maximum - minimum) / (levels - 1),
                    coloring="fill" if filled else "lines",
                ),
                autocontour=False,
                connectgaps=False,
                colorbar=dict(title="Smoothed count"),
                hovertemplate="X: %{x:.5g}<br>Y: %{y:.5g}<br>Smoothed count: %{z:.4g}<extra></extra>",
            )
        ]
    if style != "hexbin":
        return []
    from matplotlib.figure import Figure

    cells = Figure().subplots().hexbin(x, y, mincnt=1, gridsize=bins)
    centers = cells.get_offsets()
    counts = np.asarray(cells.get_array())
    polygon = cells.get_paths()[0].vertices
    highest = float(counts.max())
    distinct = np.unique(counts)
    colors = sample_colorscale("Viridis", (distinct / highest).tolist())
    traces = []
    for count, color in zip(distinct, colors, strict=True):
        vertices = centers[counts == count, None] + polygon
        xy = np.concatenate([vertices, np.full((len(vertices), 1, 2), np.nan)], axis=1).reshape(
            -1, 2
        )
        traces.append(
            go.Scatter(
                x=xy[:, 0],
                y=xy[:, 1],
                mode="lines",
                fill="toself",
                line=dict(color=color, width=0.5),
                fillcolor=color,
                hoverinfo="skip",
                showlegend=False,
            )
        )
    traces.append(
        go.Scatter(
            x=centers[:, 0],
            y=centers[:, 1],
            mode="markers",
            showlegend=False,
            marker=dict(
                size=8,
                opacity=0.02,
                color=counts,
                cmin=0,
                cmax=highest,
                colorscale="Viridis",
                showscale=True,
                colorbar=dict(title="Observation count"),
            ),
            customdata=counts,
            hovertemplate="X: %{x:.5g}<br>Y: %{y:.5g}<br>Count: %{customdata:g}<extra></extra>",
        )
    )
    return traces
