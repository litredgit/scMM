"""Processed and raw-file loading workflows for :class:`CyESIData`."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from joblib import Parallel, delayed

from ..util.peak import filter_spectrum
from .io import (
    align_frame,
    extract_peaks,
    load_single_file,
    pack_specs,
    sum_spec,
    sum_spectrum_from_file,
)

logger = logging.getLogger(__name__)


@dataclass
class DatasetState:
    """Frames and provenance needed to initialize a dataset container."""

    data: pd.DataFrame
    peak_meta: pd.DataFrame
    file_meta: dict[str, Any]
    ref_mz: float | None
    feature_meta: pd.DataFrame | None = None
    feature_snr: pd.DataFrame | None = None
    reference_frame: pd.DataFrame | None = None


@dataclass(frozen=True)
class _RawLoadConfig:
    ref_mz: float
    dtype: Any
    ppm_tol: int
    resolution: float
    points_per_fwhm: float
    snr_threshold: float
    prominence_ratio: float | None
    distance: int
    mz_range: tuple[float, float] = (100.0, 1000.0)
    rt_range: tuple | None = None
    frame_range: tuple | None = None


def load_processed_dataset(result_dir: str | Path) -> DatasetState:
    """Read the complete current worker dataset; CSV files are exports only."""
    from ._dataset_persistence import dataset_directory

    with dataset_directory(Path(result_dir).expanduser().resolve(), read_only=True) as result_path:
        return _load_processed_dataset(result_path)


def _load_processed_dataset(result_path: Path) -> DatasetState:
    with (result_path / ".meta").open(encoding="utf-8") as handle:
        file_meta = json.load(handle)
    data, peak_meta, feature_meta = _read_processed_frames(result_path)
    if data is None:
        raise FileNotFoundError(f"No processed data found in {result_path}")
    feature_meta = _normalize_feature_metadata(data, feature_meta)
    snr = _read_optional_pickle(result_path / "feature_snr.pkl")
    if snr is not None:
        if snr.shape != data.shape:
            raise ValueError("feature_snr shape must match data")
        snr.index, snr.columns = data.index.copy(), data.columns.copy()
    return DatasetState(data, peak_meta, file_meta, file_meta.get("ref_mz"), feature_meta, snr)


def _read_processed_frames(path: Path):
    required = [path / f"{name}.pkl" for name in ("data", "peak_meta", "feature_meta")]
    if not all(item.is_file() for item in required):
        raise ValueError("Unsupported processed dataset: complete current pickle frames required")
    return tuple(pd.read_pickle(item) for item in required)


def _read_optional_pickle(path: Path):
    return pd.read_pickle(path) if path.exists() else None


def _normalize_feature_metadata(
    data: pd.DataFrame,
    feature_meta: pd.DataFrame | None,
) -> pd.DataFrame:
    if len(feature_meta) != data.shape[1]:
        raise ValueError(
            "feature_meta row count does not match the number of data features: "
            f"{len(feature_meta)} != {data.shape[1]}"
        )
    result = feature_meta.copy()
    result.index = data.columns.copy()
    result.index.name = "feature_id"
    return result


def make_feature_metadata(data: pd.DataFrame) -> pd.DataFrame:
    """Create the minimal feature table for an aligned data frame."""
    metadata = pd.DataFrame({"mz": data.columns.astype(float)}, index=data.columns.copy())
    metadata.index.name = "feature_id"
    return metadata


def load_raw_file(
    file_path: str | Path,
    ref_mz: float,
    *,
    dtype=np.float64,
    ppm_tol: int = 10,
    resolution: float = 35000,
    resample_points_per_fwhm: float = 5.0,
    ms_peak_snr_threshold: float = 10.0,
    prominence_ratio: float | None = None,
    distance: int = 3,
    mz_range=(100.0, 1000.0),
    raw_timezone=None,
    rt_range=None,
    frame_range=None,
    spectrum_hook=None,
    eic_method="assigned_centroid",
) -> DatasetState:
    """Load and align one raw file without performing cell preprocessing."""
    config = _raw_config(
        ref_mz,
        dtype,
        ppm_tol,
        resolution,
        resample_points_per_fwhm,
        ms_peak_snr_threshold,
        prominence_ratio,
        distance,
        mz_range,
        rt_range,
        frame_range,
    )
    load_options = {}
    if raw_timezone is not None:
        load_options["raw_timezone"] = raw_timezone
    experiment, file_meta = load_single_file(str(file_path), format="auto", **load_options)
    return align_raw_experiment(
        experiment, file_meta, file_path, config, spectrum_hook=spectrum_hook, eic_method=eic_method
    )


def align_raw_experiment(
    experiment,
    file_meta,
    file_path,
    config: _RawLoadConfig,
    *,
    targets=None,
    reference=None,
    spectrum_hook=None,
    eic_method="assigned_centroid",
) -> DatasetState:
    """Share production feature selection/alignment with already-loaded previews."""
    file_meta = dict(file_meta)
    if targets is None:
        targets = _pick_common_targets(
            experiment, config, dtype=config.dtype, spectrum_hook=spectrum_hook
        )
    data, peak_meta, *reference_frames = align_frame(
        experiment,
        targets,
        config.ppm_tol,
        dtype=config.dtype,
        resolution_200=config.resolution,
        rt_range=config.rt_range,
        frame_range=config.frame_range,
        reference=reference,
        eic_method=eic_method,
    )
    _annotate_single_file_frames(peak_meta, file_meta)
    peak_meta["source_file"] = Path(file_path).name
    peak_meta["frame_id"] = peak_meta.index.to_numpy()
    peak_meta["acquisition_time"] = file_meta["timestamp"] + peak_meta["rt"].to_numpy()
    file_meta["ref_mz"] = config.ref_mz
    file_meta["mz_range"] = list(config.mz_range)
    file_meta["scan_selection"] = {
        "rt_seconds": config.rt_range,
        "original_frames": config.frame_range,
    }
    file_meta["peak_algorithm"] = "valley_centroid_v1"
    file_meta["eic_method"] = eic_method
    return DatasetState(
        data,
        peak_meta,
        file_meta,
        config.ref_mz,
        reference_frame=reference_frames[0] if reference_frames else None,
    )


def load_raw_directory(
    dir_path: str | Path,
    ref_mz: float,
    *,
    dtype=np.float64,
    ppm_tol: int = 10,
    resolution: float = 35000,
    resample_points_per_fwhm: float = 5.0,
    ms_peak_snr_threshold: float = 10.0,
    prominence_ratio: float | None = None,
    n_jobs: int | None = None,
    distance: int = 3,
    mz_range=(100.0, 1000.0),
    raw_timezone=None,
    rt_range=None,
    frame_range=None,
) -> DatasetState:
    """Load and align a directory of raw files without cell preprocessing."""
    config = _raw_config(
        ref_mz,
        dtype,
        ppm_tol,
        resolution,
        resample_points_per_fwhm,
        ms_peak_snr_threshold,
        prominence_ratio,
        distance,
        mz_range,
        rt_range,
        frame_range,
    )
    directory = Path(dir_path).expanduser()
    files = discover_ms_files(directory)
    logger.info("Detected %d MS files in %s", len(files), directory)
    load_options = {"raw_timezone": raw_timezone} if raw_timezone is not None else {}
    n_jobs = (
        (1 if any(Path(p).suffix.lower() == ".raw" for p in files) else -1)
        if n_jobs is None
        else n_jobs
    )
    signatures = {path: _file_signature(path) for path in files}
    targets = _directory_targets(files, config, n_jobs, **load_options)
    for path in files:
        if signatures[path] != _file_signature(path):
            raise ValueError(f"MS file changed during shared feature selection: {path}")
    alignments = Parallel(n_jobs=n_jobs)(
        delayed(_align_frame_from_file)(
            path,
            targets,
            config.ppm_tol,
            config.dtype,
            selection={
                "rt_range": config.rt_range,
                "frame_range": config.frame_range,
                "resolution_200": config.resolution,
            },
            **load_options,
        )
        for path in files
    )
    for path in files:
        if signatures[path] != _file_signature(path):
            raise ValueError(f"MS file changed during alignment: {path}")
    state = combine_aligned_files(directory.name, ref_mz, alignments)
    state.file_meta["mz_range"] = list(config.mz_range)
    return state


def _raw_config(
    ref_mz,
    dtype,
    ppm_tol,
    resolution,
    points_per_fwhm,
    snr_threshold,
    prominence_ratio,
    distance,
    mz_range=(100.0, 1000.0),
    rt_range=None,
    frame_range=None,
) -> _RawLoadConfig:
    if not np.isfinite(ref_mz) or ref_mz <= 0:
        raise ValueError("ref_mz must be a positive finite number")
    mz_range = validate_mz_range(mz_range, ref_mz)
    from .selection import validate_selection

    validate_selection(rt_range, frame_range)
    return _RawLoadConfig(
        ref_mz,
        dtype,
        ppm_tol,
        resolution,
        points_per_fwhm,
        snr_threshold,
        prominence_ratio,
        distance,
        mz_range,
        rt_range,
        frame_range,
    )


def validate_mz_range(mz_range, ref_mz=None):
    """Validate an inclusive feature-selection range, independently of plot limits."""
    values = np.asarray(mz_range, dtype=float)
    if values.shape != (2,) or not np.isfinite(values).all() or not 0 < values[0] < values[1]:
        raise ValueError("mz_range requires two finite positive ascending bounds")
    if ref_mz is not None and not values[0] <= ref_mz <= values[1]:
        raise ValueError("reference m/z must be inside mz_range")
    return tuple(float(value) for value in values)


def _file_signature(path):
    stat = Path(path).stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def discover_ms_files(directory: Path) -> list[str]:
    """Return sorted direct mzML/mzXML/Thermo RAW files (not vendor directories)."""
    if not directory.is_dir():
        raise NotADirectoryError(directory)
    files = sorted(
        str(path)
        for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() in {".mzml", ".mzxml", ".raw"}
    )
    if not files:
        raise FileNotFoundError(f"No mzML, mzXML or Thermo RAW files found in {directory}")
    return files


def _pick_common_targets(
    experiment, config: _RawLoadConfig, *, dtype=None, spectrum_hook=None
) -> np.ndarray:
    summed = sum_spec(
        experiment,
        resolution_200=config.resolution,
        points_per_fwhm=config.points_per_fwhm,
        mz_range=config.mz_range,
        rt_range=config.rt_range,
        frame_range=config.frame_range,
    )
    denoised = filter_spectrum(summed, snr_threshold=config.snr_threshold)
    peak_options = {
        "prominence_ratio": config.prominence_ratio,
        "distance": config.distance,
        "resolution_200": config.resolution,
    }
    if dtype is not None:
        peak_options["dtype"] = dtype
    targets, _ = extract_peaks(denoised, **peak_options)
    targets = targets[(targets >= config.mz_range[0]) & (targets <= config.mz_range[1])]
    if spectrum_hook is not None:
        spectrum_hook(*summed.get_peaks(), targets)
    return targets


def _directory_targets(
    files: list[str], config: _RawLoadConfig, n_jobs: int, **load_options
) -> np.ndarray:
    logger.info(
        "Summing spectra (resolution=%s, points_per_fwhm=%s)",
        config.resolution,
        config.points_per_fwhm,
    )
    spectra = Parallel(n_jobs=n_jobs, prefer="threads")(
        delayed(sum_spectrum_from_file)(
            path,
            resolution_200=config.resolution,
            points_per_fwhm=config.points_per_fwhm,
            mz_range=config.mz_range,
            rt_range=config.rt_range,
            frame_range=config.frame_range,
            **load_options,
        )
        for path in files
    )
    from dataclasses import replace

    return _pick_common_targets(
        pack_specs(spectra), replace(config, rt_range=None, frame_range=None)
    )


def _align_frame_from_file(
    file_path: str, targets, ppm_tol: int, dtype, *, selection=None, **load_options
) -> dict:
    experiment, file_meta = load_single_file(file_path, format="auto", **load_options)
    logger.info("Aligning frames from MS file %s", file_path)
    data, peak_meta = align_frame(experiment, targets, ppm_tol, dtype=dtype, **(selection or {}))
    return {"file_meta": file_meta, "data": data, "peak_meta": peak_meta}


def _annotate_single_file_frames(peak_meta: pd.DataFrame, file_meta: dict) -> None:
    max_rt = float(peak_meta["rt"].max())
    peak_meta["time"] = peak_meta["rt"] / max_rt if max_rt > 0 else 0.0
    peak_meta["label"] = file_meta["name"].split(".")[0]


def combine_aligned_files(
    directory_name: str,
    ref_mz: float,
    alignments: list[dict],
) -> DatasetState:
    """Order aligned files by acquisition time and concatenate their frames."""
    alignments = sorted(alignments, key=lambda item: item["file_meta"]["timestamp"])
    start, elapsed = _acquisition_span(alignments)
    data_frames, metadata_frames, source_metadata = [], [], []
    for alignment in alignments:
        data = alignment["data"].copy()
        peak_meta = alignment["peak_meta"].copy()
        file_meta = dict(alignment["file_meta"])
        peak_meta["time"] = (peak_meta["rt"] + file_meta["timestamp"] - start) / elapsed
        peak_meta["label"] = file_meta["name"].split(".")[0]
        data_frames.append(data)
        metadata_frames.append(peak_meta)
        source_metadata.append(file_meta)
    return DatasetState(
        data=pd.concat(data_frames, axis=0),
        peak_meta=pd.concat(metadata_frames, axis=0),
        file_meta={
            "name": directory_name,
            "ref_mz": ref_mz,
            "per_file_meta": source_metadata,
        },
        ref_mz=ref_mz,
    )


def _acquisition_span(alignments: list[dict]) -> tuple[float, float]:
    start = alignments[0]["file_meta"]["timestamp"]
    last = alignments[-1]
    end = last["file_meta"]["timestamp"] + last["peak_meta"]["rt"].iloc[-1]
    elapsed = end - start
    if elapsed <= 0:
        raise ValueError("Acquisition timestamps must span a positive duration")
    return start, elapsed
