"""Numeric and format boundaries for 0.4.0 spectra, alignment, lockmass and PRM ports."""

import io
from zipfile import ZipFile

import numpy as np
import pandas as pd
import pytest

from scMM.api.lipid_schemas import PrmSettings
from scMM.file._alignment import _sort_extracted_peaks, align_frame, target_eic
from scMM.file.lockmass import lockmass_qc
from scMM.file.prm import PRMSettings, export_prm
from scMM.file.readers.base import Spectrum
from scMM.util._cell_snr import find_cell_peaks_snr, reference_peak_widths


def test_reference_widths_on_irregular_axis_with_missing_shoulders():
    times = np.array([0, 1, 4, 7, 8, 10], dtype=float)
    values = np.c_[[0, 1, 5, 9, 5, 1], [9, 9, 9, 9, 5, 1], [0, 1, 5, 9, 5, 1]]
    baseline = np.ones_like(values)
    widths = reference_peak_widths(
        times,
        np.array([[2, 4]]),
        values,
        baseline,
        np.broadcast_to([True, True, False], values.shape),
    )
    assert widths[0, 0] == pytest.approx(4)
    assert np.isnan(widths[0, 1:]).all()


def test_parallel_feature_quantification_preserves_exact_values():
    rng = np.random.default_rng(12)
    values = np.c_[np.full(80, 10.0), rng.normal(10, 1, (80, 10))]
    values[30:34] += 100
    data = pd.DataFrame(values, columns=np.arange(100, 111))
    settings = dict(
        cell_min_signal=1, show_progress=False, feature_block_size=2, return_full_baseline=True
    )
    serial = find_cell_peaks_snr(data, 100, **settings, n_jobs=1)
    parallel = find_cell_peaks_snr(data, 100, **settings, n_jobs=2)
    pd.testing.assert_frame_equal(serial["cell_df"], parallel["cell_df"])
    np.testing.assert_array_equal(serial["feature_snr"], parallel["feature_snr"])
    np.testing.assert_array_equal(serial["baseline"], parallel["baseline"])


def test_prm_pack_uses_measured_mz_and_rejects_rounded_empty_window():
    settings = PRMSettings(
        "exploris_480",
        "Positive",
        30000,
        None,
        50,
        1,
        0,
        "Normalized",
        (25,),
        1,
        "Profile",
        5,
        True,
    )
    table = pd.DataFrame(
        {
            "feature_id": ["f1"],
            "mz": [500.1234567],
            "name": [""],
            "charge": [1],
            "start": [0.1],
            "stop": [1.4],
        }
    )
    with ZipFile(io.BytesIO(export_prm(settings, table))) as archive:
        assert "500.123457" in archive.read("targets.csv").decode()
        assert "acquisition_parameters.json" in archive.namelist()
    with pytest.raises(ValueError, match="采集时间"):
        export_prm(settings, table.assign(stop=0.100001))


def test_lock_mass_qc_excludes_competing_centroids_and_exports_same_peak_residuals():
    valid = Spectrum(
        1, 0.1, np.array([100.0004, 200.0008]), np.array([10.0, 12.0]), is_profile=False
    )
    ambiguous = Spectrum(
        2,
        0.2,
        np.array([100.0002, 100.0004, 200.0008]),
        np.array([11.0, 10.0, 12.0]),
        is_profile=False,
    )
    frames, peaks = lockmass_qc(
        [valid, ambiguous],
        masses=[100, 200],
        search_ppm=10,
        agreement_ppm=2,
        min_hits=2,
        min_intensity=1,
        resolution=35000,
    )
    assert frames.status.to_list() == ["calibrated", "insufficient"]
    assert frames.shift_ppm.iloc[0] == pytest.approx(4)
    assert peaks.residual_ppm.iloc[:2].to_list() == pytest.approx([0, 0], abs=1e-9)
    assert peaks.residual_ppm.iloc[2:].isna().all()


def test_prm_schema_accepts_json_list_and_alignment_handles_spectrum_and_nan():
    parsed = PrmSettings.model_validate(
        {
            "model": "exploris_480",
            "polarity": "Positive",
            "resolution": 30000,
            "agc": None,
            "max_it": 50,
            "isolation": 1.0,
            "hcd": [25.0, 35.0],
            "runtime": 5.0,
            "scheduled": False,
        }
    )
    assert parsed.hcd == [25.0, 35.0]
    scan = Spectrum(
        1,
        0.5,
        np.array([200.0, np.nan, 100.0]),
        np.array([50.0, 1.0, 99.0]),
        is_profile=False,
    )
    mz_s, i_s = _sort_extracted_peaks(scan.mz, scan.intensity)
    assert target_eic(
        np.array([100.0, 200.0]), mz_s, i_s, 10.0, "nearest_centroid"
    ) == pytest.approx([99.0, 50.0])
    frame, meta = align_frame(
        [scan],
        np.array([100.0, 200.0]),
        ppm=10.0,
        eic_method="nearest_centroid",
    )
    assert frame.iloc[0].to_list() == pytest.approx([99.0, 50.0])
    assert meta["ms1_tic"].iloc[0] == pytest.approx(150.0)
