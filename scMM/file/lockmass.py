"""Per-scan MS1 lock mass diagnostics adapted from SCMM-GUI 0.4.0."""
# ruff: noqa: RUF001

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pyopenms as oms

from ._spectrum import extract_peaks, orbitrap_fwhm_at_mz
from .readers.base import spectrum_iterator
from .selection import selected_frames


def _lock_peak(mz, intensity, target, config, centroid, resolution):
    radius = target * config.search_ppm * 1e-6
    # Include both shoulders when centroiding a profile peak at the search boundary.
    padding = 0 if centroid else 2 * orbitrap_fwhm_at_mz(target, resolution)
    left = mz.searchsorted(target - radius - padding)
    right = mz.searchsorted(target + radius + padding, side="right")
    masses, heights = mz[left:right], intensity[left:right]
    if not len(masses):
        return np.nan, -1
    if not centroid:
        local = oms.MSSpectrum()
        local.set_peaks((masses, heights))
        masses, heights = extract_peaks(local, resolution_200=resolution, distance=1)
    valid = (np.abs(masses - target) <= radius) & (heights > 0) & (heights >= config.min_intensity)
    candidates = masses[valid]
    # A lone lock cannot distinguish competing peaks inside its search window.
    if len(candidates) != 1:
        return np.nan, -1
    center = float(candidates[0])
    # Identify the native sample so one peak cannot count as two nearby locks.
    sample = left + int(np.abs(mz[left:right] - center).argmin())
    return (center / target - 1) * 1e6, sample


def _consensus(errors, config):
    hits = np.flatnonzero(np.isfinite(errors))
    if len(hits) < config.min_hits:
        return hits[:0], "insufficient"
    ordered = hits[np.argsort(errors[hits])]
    shifts = errors[ordered]
    stops = np.searchsorted(shifts, shifts + config.agreement_ppm, side="right")
    lengths = stops - np.arange(len(hits))
    start = int(lengths.argmax())
    size = lengths[start]
    if size < config.min_hits or size * 2 <= len(hits) or np.count_nonzero(lengths == size) > 1:
        return hits[:0], "conflict"
    return ordered[start : stops[start]], "calibrated"


def lockmass_qc(
    experiment,
    *,
    masses,
    search_ppm,
    agreement_ppm,
    min_hits,
    min_intensity,
    resolution,
    rt_range=None,
):
    masses = np.unique(np.asarray(masses, dtype=float))
    if (
        not len(masses)
        or not np.isfinite(masses).all()
        or (masses <= 0).any()
        or min_hits < 1
        or min_hits > len(masses)
    ):
        raise ValueError("锁质量须为足够数量的有限正数。")
    if (
        not np.isfinite(search_ppm)
        or search_ppm <= 0
        or not np.isfinite(agreement_ppm)
        or agreement_ppm < 0
        or not np.isfinite(min_intensity)
        or min_intensity < 0
        or not np.isfinite(resolution)
        or resolution <= 0
    ):
        raise ValueError("锁质量容差、强度阈值与分辨率须为有效有限数值。")
    config = SimpleNamespace(
        search_ppm=search_ppm,
        agreement_ppm=agreement_ppm,
        min_hits=min_hits,
        min_intensity=min_intensity,
    )
    frame_rows, peak_rows = [], []
    with spectrum_iterator(selected_frames(experiment, rt_range=rt_range)) as scans:
        for frame, spectrum in scans:
            if len(frame_rows) >= 20_000:
                raise ValueError("Lock mass 质控最多检查 20000 帧，请缩小保留时间范围。")
            mz, intensity = spectrum.get_peaks()
            valid = np.isfinite(mz) & np.isfinite(intensity)
            mz, intensity = mz[valid], intensity[valid]
            order = np.argsort(mz, kind="stable")
            mz, intensity = mz[order], intensity[order]
            centroid = (
                not spectrum.is_profile
                if hasattr(spectrum, "is_profile")
                else spectrum.getType() == oms.SpectrumSettings.SpectrumType.CENTROID
            )
            matches = [
                _lock_peak(mz, intensity, value, config, centroid, resolution) for value in masses
            ]
            errors = np.asarray([error for error, _ in matches])
            used = [sample for _, sample in matches if sample >= 0]
            for index, (_, sample) in enumerate(matches):
                if sample >= 0 and used.count(sample) > 1:
                    errors[index] = np.nan
            accepted, status = _consensus(errors, config)
            offset = np.median(errors[accepted]) if len(accepted) else np.nan
            rt = spectrum.getRT()
            frame_rows.append((frame, rt, status, offset, len(accepted)))
            for index, (mass, error) in enumerate(zip(masses, errors, strict=True)):
                residual = (error - offset) / (1 + offset * 1e-6)
                peak_rows.append((frame, rt, mass, error, residual, index in accepted))
    if not frame_rows:
        raise ValueError("所选范围没有 MS1 扫描。")
    return (
        pd.DataFrame(
            frame_rows, columns=["frame_id", "rt_seconds", "status", "shift_ppm", "locks"]
        ),
        pd.DataFrame(
            peak_rows,
            columns=["frame_id", "rt_seconds", "mz", "observed_ppm", "residual_ppm", "used"],
        ),
    )
