"""Read one measured feature across cells, including the original observation identity."""

import numpy as np
import pandas as pd
from scipy import sparse

from scMM.util.intensity import intensity_states
from scMM.util.lipid_annotation import feature_only, feature_samples
from scMM.util.observations import observation_kind

from .annotation_sources import feature_source
from .project_batch import read_batch
from .projects import child_path


def feature_cells(manager, identity, revision, *, source, feature_id, sample, order, offset):
    with manager.access(identity) as workspace:
        workspace.check(revision)
        project = workspace.require_project()
        data, key = feature_source(project, source)
        if feature_only(data) or observation_kind(data) != "cell":
            raise ValueError("此来源没有逐细胞定量。")
        if not data.var_names.is_unique:
            raise ValueError("特征标识必须唯一。")
        if feature_id not in data.var_names:
            raise ValueError("所选特征不属于当前测量来源。")
        original = data.uns.get("scmm_workbench", {}).get("original_layer")
        states = intensity_states(data)
        layer = original if original in data.layers and states.get(original) == "raw" else "X"
        view = data[:, [feature_id]]
        values = view.X if layer == "X" else view.layers[layer]
        values = values.toarray().ravel() if sparse.issparse(values) else np.asarray(values).ravel()
        samples = feature_samples(data)
        positions = np.flatnonzero(samples == sample) if sample else np.arange(data.n_obs)
        times = pd.to_numeric(
            data.obs.get("rt", pd.Series(np.nan, index=data.obs_names)), errors="coerce"
        ).to_numpy(dtype=float, na_value=np.nan)
        known = np.isfinite(values[positions])
        exact = values[positions][known]
        quantiles = np.quantile(exact, [0.25, 0.5, 0.75]) if exact.size else [None] * 3
        detected = int(np.count_nonzero(exact > 0)) if states.get(layer) == "raw" else None
        ids = data.obs_names.to_numpy(dtype=str)
        if order == "time":
            ordered = np.lexsort(
                (
                    ids[positions],
                    np.where(np.isfinite(times[positions]), times[positions], np.inf),
                    samples[positions],
                )
            )
        else:
            ordered = np.lexsort((ids[positions], np.where(known, -values[positions], np.inf)))
        selected = positions[ordered[offset : offset + 50]]
        has_raw = {
            "cell_apex_scan",
            "cell_start_scan",
            "cell_stop_scan",
            "source_identity_json",
            "sample_id",
        } <= set(data.obs)
        provenance = data.uns.get("project_batch", {})
        batch_path = provenance.get("source")
        available = set()
        if batch_path and has_raw:
            try:
                path = manager.batch_path(project, batch_path)
                for row in read_batch(path)["samples"]:
                    if row["status"] == "succeeded" and row.get("detection_directory"):
                        folder = child_path(path.parent, row["detection_directory"])
                        if all(
                            (folder / name).is_file() for name in ("detection.json", "traces.csv")
                        ):
                            available.add(row["id"])
            except (OSError, ValueError, KeyError):
                available.clear()
        included = set(provenance.get("included_samples", [])) & available

        def window_locator(i):
            if not (batch_path and has_raw):
                return None
            row = data.obs.iloc[i]
            if row["sample_id"] not in included or pd.isna(row["cell_apex_scan"]):
                return None
            return {
                "path": batch_path,
                "sample_id": str(row["sample_id"]),
                "scan": int(row["cell_apex_scan"]),
            }

        return {
            "source_identity": key,
            "layer": layer,
            "state": states.get(layer, "unknown"),
            "total": len(positions),
            "missing": int(len(positions) - exact.size),
            "detected": detected,
            "detection_rate": detected / int(exact.size)
            if detected is not None and exact.size
            else None,
            "zeros": int(np.count_nonzero(exact == 0)),
            "mean": float(np.mean(exact)) if exact.size else None,
            "quartiles": [float(value) if value is not None else None for value in quantiles],
            "has_time": bool(np.isfinite(times[positions]).any()),
            "rows": [
                {
                    "id": ids[i],
                    "sample": str(samples[i]),
                    "time": float(times[i]) if np.isfinite(times[i]) else None,
                    "intensity": float(values[i]) if np.isfinite(values[i]) else None,
                    "window": window_locator(i),
                    "raw": bool(
                        has_raw
                        and data.obs.iloc[i][
                            [
                                "cell_apex_scan",
                                "cell_start_scan",
                                "cell_stop_scan",
                                "source_identity_json",
                                "sample_id",
                            ]
                        ]
                        .notna()
                        .all()
                    ),
                }
                for i in selected
            ],
        }
