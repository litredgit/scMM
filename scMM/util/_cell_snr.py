"""Baseline-corrected cell extraction with per-feature noise estimates."""

import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
from scipy.ndimage import label, median_filter, uniform_filter1d
from tqdm.auto import tqdm

from .peak import _filter


def reference_peak_widths(times, windows, signals, baselines, reference_masks):
    """Interpolate half-height crossings around each contributing reference peak."""
    widths = np.full((len(windows), signals.shape[1]), np.nan)
    if not len(windows) or not signals.shape[1]:
        return widths
    residual = np.asarray(signals, dtype=np.float64) - baselines
    for cell, (start, stop) in enumerate(windows):
        left_edge = windows[cell - 1, 1] + 1 if cell else 0
        right_edge = windows[cell + 1, 0] if cell + 1 < len(windows) else len(times)
        for ref in np.flatnonzero(reference_masks[start : stop + 1].any(axis=0)):
            trace = residual[:, ref]
            apex = start + np.argmax(trace[start : stop + 1])
            half = trace[apex] / 2
            if half <= 0:
                continue
            left = np.flatnonzero(trace[left_edge:apex] <= half)
            right = np.flatnonzero(trace[apex + 1 : right_edge] <= half)
            if not left.size or not right.size:
                continue
            low, high = left_edge + left[-1], apex + 1 + right[0]
            first = np.interp(half, trace[low : low + 2], times[low : low + 2])
            last = np.interp(
                half, trace[high - 1 : high + 1][::-1], times[high - 1 : high + 1][::-1]
            )
            if last > first:
                widths[cell, ref] = last - first
    return widths


def find_cell_peaks_snr(
    data: pd.DataFrame,
    reference_mz,
    *,
    reference_mode: str = "union",
    reference_frame=None,
    baseline_filter=median_filter,
    baseline_window: int = 51,
    cell_signal_threshold: float = 5.0,
    feature_snr_threshold: float = 3.0,
    noise_window: int = 51,
    max_zero_fraction: float = 0.9,
    dtype=np.float32,
    n_jobs: int = 1,
    feature_block_size: int = 256,
    return_full_baseline: bool = False,
    show_progress: bool = True,
    reference_ppm_tol: float = 10.0,
    progress_callback=None,
    cell_min_signal: float = 1e5,
    detector=None,
    quantifier=None,
    **filter_kwargs,
):
    """Extract cells using reference EICs and quantify features with true SNR.

    Cell windows are detected from one or more reference EICs using a
    signal-to-baseline ratio. reference_mode combines their masks by union or
    intersection. Each reference must also exceed cell_min_signal after baseline
    subtraction (zero disables this additional condition). Feature detection is
    deliberately different: local noise is
    estimated from frames outside every detected cell, and a feature is retained
    in a cell only when its baseline-corrected apex divided by that noise standard
    deviation exceeds feature_snr_threshold.
    """
    if (
        isinstance(cell_min_signal, bool)
        or not isinstance(cell_min_signal, (int, float, np.integer, np.floating))
        or not np.isfinite(cell_min_signal)
        or cell_min_signal < 0
    ):
        raise ValueError("cell_min_signal must be a finite nonnegative number")
    if data.empty or data.shape[1] == 0:
        raise ValueError("data must be non-empty")
    if not np.isfinite(data.to_numpy()).all() or (data.to_numpy() < 0).any():
        raise ValueError("SNR extraction requires finite nonnegative intensities")
    for value in (cell_signal_threshold, feature_snr_threshold, reference_ppm_tol):
        if not np.isfinite(value) or value < 0:
            raise ValueError("thresholds must be finite and nonnegative")
    output_dtype = np.dtype(dtype)
    if output_dtype.kind != "f":
        raise TypeError("dtype must be a floating-point dtype")
    if reference_mode not in {"union", "intersection"}:
        raise ValueError("reference_mode must be 'union' or 'intersection'")
    if feature_block_size < 1 or baseline_window < 1 or noise_window < 2:
        raise ValueError("window and block sizes must be positive")
    if isinstance(n_jobs, bool) or not isinstance(n_jobs, int) or n_jobs == 0 or n_jobs < -1:
        raise ValueError("n_jobs must be -1 or a positive integer")
    if not 0 <= max_zero_fraction <= 1:
        raise ValueError("max_zero_fraction must be between 0 and 1")

    references = np.atleast_1d(reference_mz).astype(np.float64)
    if references.size == 0 or not np.all(np.isfinite(references) & (references > 0)):
        raise ValueError("reference_mz must contain at least one finite value")

    X = data.to_numpy(dtype=output_dtype, copy=False)
    eps = np.finfo(output_dtype).eps
    if detector is None:
        reference_data = data if reference_frame is None else reference_frame
        mz_values = np.asarray(reference_data.columns, dtype=np.float64)
        requested_indices = np.asarray(
            [int(np.abs(mz_values - value).argmin()) for value in references],
            dtype=np.int64,
        )
        errors = np.abs(mz_values[requested_indices] - references) / references * 1e6
        if np.any(errors > reference_ppm_tol):
            raise ValueError("reference m/z not detected within reference_ppm_tol")
        reference_indices = np.unique(requested_indices)
        matched_reference_mz = mz_values[reference_indices]

        reference_signal = reference_data.to_numpy(dtype=output_dtype, copy=False)[
            :, reference_indices
        ]
        if reference_frame is not None and (
            not reference_frame.index.equals(data.index)
            or not np.isfinite(reference_signal).all()
            or (reference_signal < 0).any()
        ):
            raise ValueError(
                "Reference signals must match the selected scans and be finite and nonnegative"
            )
        reference_baseline = _filter(
            reference_signal,
            size=baseline_window,
            filter=baseline_filter,
            **filter_kwargs,
        )
        reference_ratio = reference_signal / np.maximum(reference_baseline, eps)
        reference_masks = reference_ratio > float(cell_signal_threshold)
        if cell_min_signal > 0:
            reference_masks &= reference_signal - reference_baseline > cell_min_signal
        cell_mask = (
            np.any(reference_masks, axis=1)
            if reference_mode == "union"
            else np.all(reference_masks, axis=1)
        )

        labeled_mask, n_cells = label(cell_mask.astype(np.int8))
        padded = np.concatenate(([False], cell_mask, [False]))
        transitions = np.diff(padded.astype(np.int8))
        starts = np.flatnonzero(transitions == 1)
        stops = np.flatnonzero(transitions == -1)
        window_slices = [
            slice(int(start), int(stop)) for start, stop in zip(starts, stops, strict=True)
        ]
        if len(window_slices) != n_cells:
            raise RuntimeError("cell-window labeling produced inconsistent results")

        reference_score = np.mean(reference_ratio, axis=1)
        peak_frames = np.asarray(
            [slc.start + int(np.argmax(reference_score[slc])) for slc in window_slices],
            dtype=np.int64,
        )
        window_ranges = [(slc.start, slc.stop - 1) for slc in window_slices]
        background_mask = ~np.any(reference_masks, axis=1)
        reference_matches = [
            {
                "requested": float(requested),
                "matched": float(mz_values[index]),
                "ppm_error": float(error),
            }
            for requested, index, error in zip(references, requested_indices, errors, strict=True)
        ]
    else:
        events = detector(data)
        n_cells = len(events)
        labeled_mask = np.zeros(len(X), dtype=np.int64)
        peak_frames = np.asarray([apex for _, apex, _ in events], dtype=np.int64)
        window_ranges = [(start, stop) for start, _, stop in events]
        window_slices = [slice(start, stop + 1) for start, stop in window_ranges]
        for index, window in enumerate(window_slices, start=1):
            labeled_mask[window] = index
        cell_mask = labeled_mask > 0
        background_mask = ~cell_mask
        reference_indices = np.empty(0, dtype=np.int64)
        matched_reference_mz = np.empty(0, dtype=np.float64)
        reference_baseline = np.empty((len(X), 0))
        reference_signal = np.empty((len(X), 0))
        reference_ratio = np.empty((len(X), 0))
        reference_matches = []
        reference_masks = np.empty((len(X), 0), dtype=bool)

    detection = {
        "cell_mask": cell_mask,
        "labeled_mask": labeled_mask,
        "reference_baseline": reference_baseline,
        "reference_signal": reference_signal,
        "reference_ratio": reference_ratio,
        "reference_indices": reference_indices,
        "reference_mz_matched": matched_reference_mz,
        "reference_matches": reference_matches,
        "reference_masks": reference_masks,
        "peak_frames": peak_frames,
        "window_ranges": window_ranges,
    }
    if quantifier is not None:
        return {
            **detection,
            "cell_df": quantifier(data, window_ranges, peak_frames),
            "baseline": None,
            "feature_snr": None,
        }

    _, n_features = X.shape
    baseline_full = np.empty_like(X) if return_full_baseline else None
    cell_matrix = np.zeros((n_cells, n_features), dtype=output_dtype)
    feature_snr = np.zeros((n_cells, n_features), dtype=output_dtype)
    non_cell = background_mask.astype(np.float64)[:, None]
    count = np.rint(
        uniform_filter1d(non_cell, size=noise_window, axis=0, mode="constant", cval=0.0)
        * noise_window
    ).astype(np.int64)

    progress = tqdm(
        range(0, n_features, feature_block_size),
        total=(n_features + feature_block_size - 1) // feature_block_size,
        desc="Cell feature extraction",
        unit="block",
        disable=not show_progress,
    )
    if progress_callback is not None:
        progress_callback(0.0, "Extracting SNR cell features")

    def quantify_block(col_start):
        col_stop = min(col_start + feature_block_size, n_features)
        X_block = X[:, col_start:col_stop]
        baseline = _filter(
            X_block,
            size=baseline_window,
            filter=baseline_filter,
            **filter_kwargs,
        )
        residual = X_block.astype(np.float64, copy=False) - baseline
        if baseline_full is not None:
            baseline_full[:, col_start:col_stop] = baseline

        sum_ = (
            uniform_filter1d(
                residual * non_cell,
                size=noise_window,
                axis=0,
                mode="constant",
                cval=0.0,
            )
            * noise_window
        )
        sum_sq = (
            uniform_filter1d(
                residual * residual * non_cell,
                size=noise_window,
                axis=0,
                mode="constant",
                cval=0.0,
            )
            * noise_window
        )
        mean = np.divide(sum_, count, out=np.zeros_like(sum_), where=count > 0)
        mean_square = np.divide(sum_sq, count, out=np.zeros_like(sum_sq), where=count > 1)
        square_mean = mean * mean
        variance = mean_square - square_mean
        # Moment subtraction is ill-conditioned when the variance approaches
        # the roundoff of the two terms. Recompute only affected coordinates.
        tolerance = 64 * np.finfo(np.float64).eps * (np.abs(mean_square) + square_mean)
        uncertain = (count > 1) & (tolerance > 0) & (variance <= tolerance)
        for row in np.flatnonzero(uncertain.any(axis=1)):
            start = max(0, row - noise_window // 2)
            stop = min(len(residual), row + (noise_window + 1) // 2)
            selected = background_mask[start:stop]
            columns = np.flatnonzero(uncertain[row])
            window = residual[start:stop][np.ix_(selected, columns)]
            variance[row, columns] = np.var(window - window[0], axis=0, dtype=np.float64)
        noise = np.sqrt(np.maximum(variance, 0.0))

        background = residual[background_mask]
        if background.shape[0] > 1:
            global_noise = np.nanstd(background, axis=0, ddof=1)
        else:
            global_noise = np.nanstd(residual, axis=0)
        global_noise = np.maximum(global_noise, eps)
        noise = np.where((count > 1) & (noise > eps), noise, global_noise[None, :])

        for cell_i, slc in enumerate(window_slices):
            corrected_window = residual[slc]
            apex_local = np.argmax(corrected_window, axis=0)
            feature_index = np.arange(col_stop - col_start)
            corrected_apex = np.maximum(corrected_window[apex_local, feature_index], 0.0)
            absolute_apex = slc.start + apex_local
            local_noise = noise[absolute_apex, feature_index]
            snr = corrected_apex / np.maximum(local_noise, eps)
            detected = snr >= float(feature_snr_threshold)
            cell_matrix[cell_i, col_start:col_stop] = np.where(
                detected, corrected_apex, 0.0
            ).astype(output_dtype, copy=False)
            feature_snr[cell_i, col_start:col_stop] = snr.astype(output_dtype, copy=False)
        return col_stop

    def report(col_stop):
        if progress_callback is not None:
            progress_callback(col_stop / n_features, "Extracting SNR cell features")

    allocated = os.process_cpu_count() if hasattr(os, "process_cpu_count") else os.cpu_count()
    requested_workers = (allocated or 1) if n_jobs == -1 else n_jobs
    # The working arrays are roughly ten float64 matrices per block.
    bytes_per_block = 80 * len(X) * min(n_features, feature_block_size)
    memory_slots = max(1, 512 * 1024**2 // max(1, bytes_per_block))
    workers = min(requested_workers, allocated or 1, len(progress), memory_slots)
    if workers <= 1:
        for start in progress:
            report(quantify_block(start))
    else:
        from itertools import islice

        starts = iter(range(0, n_features, feature_block_size))
        try:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                while batch := list(islice(starts, workers)):
                    for stop in pool.map(quantify_block, batch):
                        progress.update()
                        report(stop)
        finally:
            progress.close()

    if n_cells:
        zero_fraction_values = np.mean(cell_matrix == 0, axis=0)
    else:
        zero_fraction_values = np.ones(n_features, dtype=np.float64)
    keep_mask = zero_fraction_values <= max_zero_fraction
    cell_df = pd.DataFrame(
        cell_matrix[:, keep_mask],
        index=pd.RangeIndex(n_cells, name="cell"),
        columns=data.columns[keep_mask],
        copy=False,
    )

    return {
        **detection,
        "cell_df": cell_df,
        "baseline": baseline_full,
        "feature_snr": feature_snr[:, keep_mask],
        "zero_fraction": pd.Series(zero_fraction_values, index=data.columns),
        "kept_columns": pd.Series(keep_mask, index=data.columns),
    }
