"""Raw preview plots and display-only downsampling."""

import numpy as np
import pandas as pd
from plotly import graph_objects as go

from .presentation import style_figure


def cell_window_records(result):
    frame = result.traces
    if "frame_id" not in frame:
        return []
    return [
        {
            "start": float(frame.rt_seconds.iloc[start]),
            "stop": float(frame.rt_seconds.iloc[stop]),
            "apex": float(peak.rt_seconds),
            "scan": int(peak.frame_id),
        }
        for (start, stop), peak in zip(
            result.window_ranges, frame.loc[frame.cell_apex].itertuples(), strict=True
        )
    ]


def cell_detection_figure(result, *, show_tic=False):
    """Render full cell windows with linear shape construction and unchanged traces."""
    frame = result.traces
    has_net = "net_0" in frame
    figure = go.Figure()
    net = go.Figure()
    peaks = frame.loc[frame.cell_apex]
    if show_tic:
        if "ms1_tic" not in frame:
            raise ValueError("此提取结果未保存 MS1 TIC。")
        display = _peak_preserving_downsample(frame, 30_000, "ms1_tic")
        figure.add_scattergl(x=display.rt_seconds, y=display.ms1_tic, name="MS1 TIC", mode="lines")
        figure.add_scatter(x=peaks.rt_seconds, y=peaks.ms1_tic, name="Cell apices", mode="markers")
    elif "aligned_intensity" in frame:
        display = _peak_preserving_downsample(frame, 30_000, "aligned_intensity")
        figure.add_scattergl(
            x=display.rt_seconds,
            y=display.aligned_intensity,
            name="Aligned MS1 signal",
            mode="lines",
        )
        figure.add_scatter(
            x=peaks.rt_seconds, y=peaks.aligned_intensity, name="Cell apices", mode="markers"
        )
    for i, mass in enumerate(() if show_tic else result.reference_mz):
        display = _peak_preserving_downsample(frame, 30_000, f"reference_{i}")
        figure.add_scattergl(
            x=display.rt_seconds,
            y=display[f"reference_{i}"],
            name=f"m/z {mass:.4f}",
            mode="lines",
        )
        figure.add_scatter(
            x=peaks.rt_seconds,
            y=peaks[f"reference_{i}"],
            mode="markers",
            name=f"Apex {mass:.4f}",
            text=[f"Cell {index + 1}" for index in range(len(peaks))],
        )
        if has_net:
            net.add_scattergl(
                x=display.rt_seconds,
                y=display[f"net_{i}"],
                name=f"Net signal {mass:.4f}",
                mode="lines",
            )
            net.add_scattergl(
                x=display.rt_seconds,
                y=display[f"threshold_{i}"],
                name=f"Threshold {mass:.4f}",
                line={"dash": "dash"},
                mode="lines",
            )
    times = frame.rt_seconds.to_numpy()
    figure.update_layout(
        title="Stored MS1 TIC and cell windows"
        if show_tic
        else "Cell windows and apices"
        if "aligned_intensity" in frame
        else "Cell windows and reference apices",
        xaxis_title="RT (s)",
        yaxis_title="Intensity",
        meta={
            "scmm_chromatogram": True,
            "relative_intensity_allowed": False,
            "reference_mz": list(result.reference_mz),
            "window_ranges": result.window_ranges,
            "cell_windows": cell_window_records(result),
            "export_tables": {"traces": frame.to_csv(index=False)},
        },
        shapes=[
            dict(
                type="rect",
                xref="x",
                yref="y domain",
                x0=times[start],
                x1=times[stop],
                y0=0,
                y1=1,
                fillcolor="green",
                opacity=0.12,
                line_width=0,
            )
            for start, stop in result.window_ranges
        ],
    )
    if has_net and not show_tic:
        net.update_layout(
            xaxis_title="RT (s)",
            yaxis_title="Net intensity",
            meta={"scmm_chromatogram": True, "relative_intensity_allowed": False},
        )
        figure.layout.meta["net_diagnostics"] = style_figure(net).to_plotly_json()
    return style_figure(figure)


def _peak_preserving_downsample(
    frame: pd.DataFrame,
    max_points: int,
    intensity_column: str,
    *,
    absolute: bool = False,
) -> pd.DataFrame:
    if len(frame) <= max_points:
        return frame
    groups = np.arange(len(frame)) * max_points // len(frame)
    intensity = frame[intensity_column]
    if absolute:
        intensity = intensity.abs()
    positions = intensity.groupby(groups, sort=True).idxmax()
    return frame.loc[positions].sort_index()
