"""Stable display sorting; never modifies scientific scores or review records."""

import math

import numpy as np

from scMM.util.lipid_annotation import feature_only, feature_samples


def sorted_rows(rows, key, descending=False):
    if key == "recommended":
        return list(rows)
    field = "ppm_error" if key == "abs_ppm_error" else key

    def value(row):
        item = row.get("sample_name", row.get(field)) if field == "sample" else row.get(field)
        if field == "rule_score" and not row.get("scored", True):
            return None
        if key == "abs_ppm_error" and item is not None:
            item = abs(item)
        return item.casefold() if isinstance(item, str) else item

    present, missing = [], []
    for row in rows:
        item = value(row)
        if item is None or (isinstance(item, float) and not math.isfinite(item)):
            missing.append(row)
        else:
            present.append(row)
    return sorted(present, key=value, reverse=descending) + missing


def intensity_sort(data, version, rows, *, isotope=False):
    """Use mean measured intensity for the feature, in the relation sample when given."""
    if feature_only(data) or not rows:
        return rows
    layer = version["intensity_layer"]
    values = data.X if layer in {"", "X"} else data.layers[layer]
    feature_ids = {feature: index for index, feature in enumerate(data.var_names)}
    samples = feature_samples(data) if isotope else None
    sample_means = {}
    for row in rows:
        sample = row["sample"] if isotope else ""
        if sample not in sample_means:
            selected = values[samples == sample] if isotope else values
            if not selected.shape[0]:
                sample_means[sample] = None
            else:
                sample_means[sample] = np.asarray(selected.mean(axis=0)).ravel()
    field = "isotope_feature_id" if isotope else "feature_id"
    result = []
    for row in rows:
        row = dict(row)
        mean = sample_means[row["sample"] if isotope else ""]
        index = feature_ids.get(row[field])
        if mean is not None and index is not None and np.isfinite(mean[index]):
            row["intensity"] = float(mean[index])
        result.append(row)
    return result
