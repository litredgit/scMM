# ruff: noqa: RUF001
"""Session-local datasets, revision-bound results and reversible preprocessing."""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

import numpy as np
import pandas as pd
from anndata import read_h5ad
from sklearn.ensemble import IsolationForest

from scMM.analysis.embedding import reduce_dimension
from scMM.analysis.quality import quality_metrics
from scMM.analysis.statistics import differential_features, marker_features
from scMM.ion.semantics import transform_value_state, value_states, write_value_states
from scMM.util.intensity import intensity_states, transformed_state, write_intensity_states
from scMM.util.normalize import normalize
from scMM.util.observations import observation_kind

from .result_catalog import serialize_reports, stale_metadata_results


def dense(matrix):
    return matrix.toarray() if hasattr(matrix, "toarray") else np.asarray(matrix)


def read_dataset(storage, label, selected_path):
    """Read an independent H5AD within a configured storage root."""
    path = storage.resolve(label, selected_path)
    if path.is_file() and path.suffix.lower() == ".h5ad":
        return read_h5ad(path)
    raise ValueError("仅支持独立 H5AD 文件; 不再支持历史结果目录")


class AnalysisWorkspace:
    """One dataset per session. Changes are transactional and invalidate results.

    X contains the active preprocessing version. Layers preserve input and every
    committed transformation on the current axes. Reset restores the session's
    entire initial dataset, including rows/columns removed by filtering.
    """

    def __init__(self):
        self.data = None
        self._original = None
        self._selection_source = None
        self.dataset_id = ""
        self.revision = 0
        self.source = ""
        self.results = {}
        self._result_identities = {}

    @property
    def token(self):
        return self.dataset_id, self.revision

    def require_features(self):
        if self.data is None:
            raise ValueError("Load a processed dataset first")
        return self.data

    def require_data(self):
        data = self.require_features()
        if data.n_obs == 0:
            raise ValueError("当前仅有特征表，缺少定量矩阵；请先导入细胞或样本定量数据。")
        return data

    def replace(self, data, *, source=""):
        candidate = data.copy()
        self._validate(candidate)
        metadata = candidate.uns.setdefault("scmm_workbench", {})
        if not isinstance(metadata, dict):
            raise ValueError("invalid scmm_workbench metadata")
        if metadata.get("schema_version", 1) != 1:
            raise ValueError("unsupported scmm_workbench schema version")
        states = intensity_states(candidate)
        semantics = value_states(candidate)
        metadata["schema_version"] = 1
        if "original_layer" not in metadata:
            layer = self._layer_key(candidate, "input")
            candidate.layers[layer] = candidate.X.copy()
            metadata["original_layer"] = layer
            states[layer] = states["X"]
            semantics[layer] = deepcopy(semantics["X"])
        if metadata["original_layer"] not in candidate.layers:
            raise ValueError("preprocessing input layer is missing")
        metadata.setdefault("history_json", "[]")
        # Validate serialized history before replacing a usable session.
        if not isinstance(json.loads(metadata["history_json"]), list):
            raise ValueError("invalid preprocessing history")
        write_intensity_states(candidate, states)
        write_value_states(candidate, semantics)
        self.dataset_id = uuid4().hex
        self.revision = 0
        self.source = str(source)
        self.data = candidate
        self._original = candidate.copy()
        self._selection_source = None
        self.results.clear()
        self._result_identities.clear()

    @staticmethod
    def _validate(data):
        from scMM.util.observations import observation_kind

        observation_kind(data)
        feature_only = False
        if "scmm_exchange_json" in data.uns:
            try:
                exchange = json.loads(data.uns["scmm_exchange_json"])
                feature_only = (
                    exchange.get("schema_version") == 1
                    and exchange.get("kind") == "feature_only"
                    and exchange.get("quantitation_available") is False
                )
            except (TypeError, ValueError, AttributeError) as exc:
                raise ValueError("invalid module exchange metadata") from exc
        if data.n_vars < 1 or (data.n_obs < 1 and not feature_only):
            raise ValueError("dataset must have at least one observation and one feature")
        if feature_only and data.n_obs != 0:
            raise ValueError("feature-only data must not contain fabricated observations")
        if not data.obs_names.is_unique or not data.var_names.is_unique:
            raise ValueError("observation and feature identifiers must be unique")
        from scipy import sparse

        if not np.isfinite(data.X.data if sparse.issparse(data.X) else data.X).all():
            raise ValueError("dataset X must contain finite values")

    @staticmethod
    def _layer_key(data, operation):
        number = 0
        while f"scmm_{operation}_{number}" in data.layers:
            number += 1
        return f"scmm_{operation}_{number}"

    @staticmethod
    def _clear_derived(data):
        from scMM.util.lifecycle import invalidate_derived

        invalidate_derived(data)

    def _commit(self, candidate, operation, parameters, *, clear_derived=True, save_layer=True):
        if self._selection_source is not None and operation not in {
            "selection_labels",
            "reset",
            "reduce",
            "cluster",
            "latent",
        }:
            raise ValueError("请先关闭全部标签筛选再改变矩阵；或重置到预处理起点。")
        self._validate(candidate)
        states = intensity_states(candidate)
        semantics = value_states(candidate)
        if operation == "restore":
            semantics["X"] = deepcopy(
                semantics.get(
                    parameters["layer"],
                    {"space": "unknown", "imputed": False, "normalization": [], "history": []},
                )
            )
            states["X"] = states.get(parameters["layer"], "unknown")
        elif operation != "reset":
            source = (
                (parameters.get("layer") or "X")
                if operation in {"plugin_preprocess", "batch_correction"}
                else "X"
            )
            semantics["X"] = transform_value_state(semantics[source], operation, parameters)
            states["X"] = transformed_state(states[source], operation, parameters)
        # Reset's candidate is the full baseline, including its actual X lineage.
        if clear_derived:
            self._clear_derived(candidate)
        metadata = candidate.uns.setdefault("scmm_workbench", {})
        history = json.loads(metadata.get("history_json", "[]"))
        layer = ""
        if save_layer:
            layer = self._layer_key(candidate, operation)
            candidate.layers[layer] = candidate.X.copy()
            states[layer] = states["X"]
            semantics[layer] = deepcopy(semantics["X"])
        write_value_states(candidate, semantics)
        write_intensity_states(candidate, states)
        history.append(
            {
                "operation": operation,
                "parameters": parameters,
                "layer": layer,
                "dataset_id": self.dataset_id,
                "revision": self.revision + 1,
                "shape": list(candidate.shape),
                "at": datetime.now(UTC).isoformat(),
            }
        )
        metadata["history_json"] = json.dumps(history, ensure_ascii=False)
        self.data = candidate
        self.revision += 1
        if clear_derived:
            self.results.clear()
            self._result_identities.clear()
        else:
            # Additive embeddings/annotations do not alter existing analysis inputs.
            self.results = {key: (self.token, value) for key, (_, value) in self.results.items()}

    def normalize(self, method, *, scale=1.0, axis=None, reference="median"):
        from scMM.analysis.preprocessing import normalization_options
        from scMM.util.normalize import pqn_with_counts

        params = normalization_options(method, scale=scale, axis=axis, reference=reference)
        candidate = self.require_data().copy()
        history = {"method": method, "effective_parameters": params}
        try:
            with np.errstate(over="raise", invalid="raise", divide="raise"):
                if method == "pqn":
                    candidate.X, counts = pqn_with_counts(dense(candidate.X), params)
                    key = uuid4().hex
                    metadata = candidate.uns.setdefault("scmm_workbench", {})
                    metadata.setdefault("pqn_diagnostics", {})[key] = {
                        "observation_ids": candidate.obs_names.to_numpy(dtype=str),
                        "joint_detection_counts": counts,
                    }
                    history["pqn_diagnostic"] = key
                else:
                    candidate.X = normalize(dense(candidate.X), method=method, norm_kwargs=params)
        except FloatingPointError as exc:
            raise ValueError("normalization is undefined for these values and parameters") from exc
        if method in {"pqn", "log", "quantile"}:
            history["method_version"] = 2
        self._commit(candidate, "normalize", history)

    def impute(self, method="median", *, n_neighbors=5, weights="uniform"):
        from scMM.analysis.preprocessing import imputation_estimator

        candidate = self.require_data().copy()
        estimator, params = imputation_estimator(method, candidate.n_obs, n_neighbors, weights)
        candidate.X = estimator.fit_transform(dense(candidate.X))
        self._commit(
            candidate,
            "impute",
            {"method": method, "missing_values": 0, "effective_parameters": params},
        )

    def batch_correction(self, **options):
        from scMM.analysis.batch_correction import correct

        data = self.require_data()
        values = correct(data, **options)
        candidate = data.copy()
        candidate.X = values
        self._commit(candidate, "batch_correction", {**options, "method_version": 1})

    def filter(self, *, min_total=0.0, min_detected=0.2, min_feature_fraction=0.2):
        data = self.require_data()
        if (
            not np.isfinite([min_total, min_detected, min_feature_fraction]).all()
            or min_total < 0
            or not 0 <= min_detected <= 1
            or not 0 <= min_feature_fraction <= 1
        ):
            raise ValueError("invalid QC filter thresholds")
        X = dense(data.X)
        rows = (X.sum(axis=1) >= min_total) & ((X > 0).mean(axis=1) >= min_detected)
        if not rows.any():
            raise ValueError("QC filter would remove every observation")
        columns = (X[rows] > 0).mean(axis=0) >= min_feature_fraction
        candidate = data[rows, columns].copy()
        self._commit(
            candidate,
            "filter",
            {
                "min_total": min_total,
                "min_detected": min_detected,
                "min_feature_fraction": min_feature_fraction,
            },
        )

    def subset(self, *, cell_ids=None, feature_ids=None):
        data = self.require_data()
        if cell_ids is None and feature_ids is None:
            raise ValueError("select stable cell IDs or feature IDs explicitly")

        def selected(values, index, name):
            if values is None:
                return list(index)
            if not isinstance(values, (list, tuple)) or not values:
                raise ValueError(f"{name} must be a non-empty list of stable IDs")
            if any(not isinstance(v, str) for v in values) or len(set(values)) != len(values):
                raise ValueError(f"{name} must contain unique string IDs")
            missing = set(values) - set(index)
            if missing:
                raise ValueError(f"{name} contains unknown IDs")
            return list(values)

        rows = selected(cell_ids, data.obs_names, "cell_ids")
        columns = selected(feature_ids, data.var_names, "feature_ids")
        candidate = data[rows, columns].copy()
        self._commit(
            candidate,
            "subset",
            {
                "cell_ids": cell_ids,
                "feature_ids": feature_ids,
                "cells": len(rows),
                "features": len(columns),
            },
        )

    def remove_outliers(
        self,
        contamination=0.05,
        random_state=42,
        *,
        n_estimators=100,
        max_samples="auto",
        max_features=1.0,
        bootstrap=False,
    ):
        from scMM.analysis.preprocessing import outlier_options

        data = self.require_data()
        params = outlier_options(
            data.shape,
            contamination=contamination,
            random_state=random_state,
            n_estimators=n_estimators,
            max_samples=max_samples,
            max_features=max_features,
            bootstrap=bootstrap,
        )
        keep = IsolationForest(**params).fit_predict(dense(data.X)) == 1
        self._commit(data[keep].copy(), "outliers", {**params, "effective_parameters": params})

    def restore(self, layer):
        candidate = self.require_data().copy()
        candidate.X = candidate.layers[layer].copy()
        self._commit(candidate, "restore", {"layer": layer})

    def reset(self):
        self.require_data()
        self._commit(self._original.copy(), "reset", {}, clear_derived=True)
        self._selection_source = None

    def put_result(self, name, value, token):
        if token != self.token:
            raise RuntimeError("Dataset changed; discard stale analysis result")
        from .analysis_inputs import workspace_input

        if "scmm_analysis_input_json" in self.require_data().uns:
            if isinstance(value, dict):
                input_layer = (
                    value.get("test_layer")
                    or value.get("layer")
                    or value.get("parameters", {}).get("layer")
                )
                if name == "shap":
                    input_layer = self.result("supervised").layer
                value.setdefault("input", workspace_input(self, layer=input_layer, purpose=name))
                if name == "differential":
                    value["effect_input"] = workspace_input(
                        self,
                        layer=value.get("effect_layer") or value.get("layer"),
                        purpose="fold_change",
                    )
            elif hasattr(value, "__dict__"):
                value.scmm_analysis_input = workspace_input(
                    self, layer=getattr(value, "layer", None), purpose=name
                )
        previous = self.results.get(name)
        if previous is None or previous[1] is not value or name not in self._result_identities:
            self._result_identities[name] = uuid4().hex
        self.results[name] = (token, value)

    def result(self, name):
        token, value = self.results[name]
        if token != self.token:
            raise RuntimeError("Stale analysis result")
        return value

    def sync_sample_metadata(self, samples, mapping=None, source_key="sample", *, isolated=False):
        """Stage current/reset metadata; return fields changed on current data."""
        if self.data is None:
            return set()
        lookup = {s["id"]: s for s in samples}
        names = {}
        for sample in samples:
            names.setdefault(sample["name"], []).append(sample["id"])
        current_changes, baseline_changes = set(), set()

        # Only an unpublished project candidate owns all three independent copies.
        def staged(data):
            return data if isolated or data is None else data.copy()

        current = staged(self.data)
        baseline = staged(self._original)
        selection = staged(self._selection_source)
        pool_changes = set()
        for data, changed in (
            (current, current_changes),
            (baseline, baseline_changes),
            (selection, pool_changes),
        ):
            if data is None:
                continue
            ids = (
                data.obs["sample_id"].astype(str).copy()
                if "sample_id" in data.obs
                else pd.Series("", index=data.obs_names)
            )
            if source_key in data.obs:
                for index, name in data.obs[source_key].astype(str).items():
                    if ids.loc[index] not in lookup:
                        candidates = names.get(name, [])
                        ids.loc[index] = (mapping or {}).get(
                            name, candidates[0] if len(candidates) == 1 else ""
                        )
            valid = ids.isin(lookup)
            if not valid.any():
                continue
            if "sample_id" not in data.obs or not data.obs["sample_id"].astype(str).equals(ids):
                changed.add("sample_id")
                data.obs["sample_id"] = ids
            for column, key in (
                ("sample", "name"),
                ("group", "group"),
                ("subject", "subject"),
                ("batch", "batch"),
            ):
                previous = (
                    data.obs[column].astype(str)
                    if column in data.obs
                    else pd.Series("", index=data.obs_names)
                )
                update_mask = valid & ids.map(
                    lambda identity, key=key: (
                        key not in lookup.get(identity, {}).get("metadata_unresolved", [])
                    )
                )
                values = ids.loc[update_mask].map(
                    lambda identity, key=key: str(lookup[identity][key])
                )
                if column not in data.obs or not previous.loc[update_mask].equals(values):
                    changed.add(column)
                    data.obs[column] = previous
                    data.obs.loc[update_mask, column] = values
        if not current_changes and not baseline_changes and not pool_changes:
            return set()
        from scMM.util.lifecycle import (
            invalidate_observation_embeddings,
            invalidate_observation_reports,
        )

        for data, changed in (
            (current, current_changes),
            (baseline, baseline_changes),
            (selection, pool_changes),
        ):
            if data is not None:
                changed.update(invalidate_observation_embeddings(data, changed))
                invalidate_observation_reports(data, changed)
        values = {name: value for name, (_, value) in self.results.items()}
        stale = stale_metadata_results(values, current_changes)
        remaining = {name: value for name, value in values.items() if name not in stale}
        self.data, self._original, self._selection_source = current, baseline, selection
        self.revision += 1
        self.results = {key: (self.token, value) for key, value in remaining.items()}
        self._result_identities = {
            key: value for key, value in self._result_identities.items() if key in remaining
        }
        return current_changes

    def qc(self):
        return quality_metrics(self.require_data())

    def reduce(self, method, *, store_key, **options):
        candidate = self.require_data().copy()
        if store_key in candidate.obsm:
            raise ValueError("Embedding key already exists; choose a new key")
        reduce_dimension(candidate, method, store_key=store_key, **options)
        self._commit(
            candidate,
            "reduce",
            {"method": method, "store_key": store_key, **options},
            clear_derived=False,
            save_layer=False,
        )

    def cluster(
        self,
        method,
        *,
        use_rep="X",
        key="clusters",
        n_clusters=3,
        n_neighbors=15,
        random_state=42,
        eps=0.5,
        min_samples=5,
        resolution=1.0,
        n_init=10,
        max_iter=300,
        tol=1e-4,
        linkage="ward",
        metric="euclidean",
        n_iterations=2,
        threshold=1e-7,
        max_level=None,
    ):
        from scMM.analysis.clustering import cluster_matrix

        candidate = self.require_data().copy()
        if key in candidate.obs:
            raise ValueError("Observation key already exists; choose a new key")
        X = dense(candidate.X if use_rep == "X" else candidate.obsm[use_rep])
        labels, effective = cluster_matrix(
            X,
            method,
            n_clusters=n_clusters,
            n_neighbors=n_neighbors,
            random_state=random_state,
            eps=eps,
            min_samples=min_samples,
            resolution=resolution,
            n_init=n_init,
            max_iter=max_iter,
            tol=tol,
            linkage=linkage,
            metric=metric,
            n_iterations=n_iterations,
            threshold=threshold,
            max_level=max_level,
        )
        candidate.obs[key] = pd.Categorical(labels.astype(str))
        metadata = candidate.uns["scmm_workbench"]
        metadata["derived_obs"] = [*metadata.get("derived_obs", []), key]
        self._commit(
            candidate,
            "cluster",
            {
                "method": method,
                "source": use_rep,
                "key": key,
                "n_clusters": n_clusters,
                "n_neighbors": n_neighbors,
                "random_state": random_state,
                "effective_parameters": effective,
            },
            clear_derived=False,
            save_layer=False,
        )

    def differential(
        self,
        group_key,
        group_a,
        group_b,
        *,
        method="mannwhitney",
        layer=None,
        effect_layer=None,
        test_layer=None,
    ):
        self.results.pop("differential", None)
        token = self.token
        table = differential_features(
            self.require_data(),
            group_key,
            group_a,
            group_b,
            method=method,
            layer=layer,
            effect_layer=effect_layer,
            test_layer=test_layer,
        )
        result = {
            "table": table,
            "group_key": group_key,
            "group_a": str(group_a),
            "group_b": str(group_b),
            "method": method,
            "layer": layer,
            "effect_layer": effect_layer,
            "test_layer": test_layer,
            "statistical_unit": observation_kind(self.require_data()),
            "numerical_inputs": table.attrs["input"],
        }
        self.put_result("differential", result, token)
        return result

    def train(self, label_key, *, group_key=None, layer=None, model="logistic", **options):
        from scMM.plugins._supervised import train

        return train(self, label_key, group_key=group_key, layer=layer, model=model, **options)

    def markers(
        self, group_key, *, method="mannwhitney", layer=None, effect_layer=None, test_layer=None
    ):
        self.results.pop("markers", None)
        token = self.token
        result = {"group_key": group_key, "method": method, "layer": layer}
        if method == "classifier":
            if effect_layer is not None or test_layer is not None:
                raise ValueError("classifier markers accept layer only")
            from scMM.analysis.markers import classifier_markers

            result["table"] = classifier_markers(self.require_data(), group_key, layer=layer)
        else:
            result["table"] = marker_features(
                self.require_data(),
                group_key,
                method=method,
                layer=layer,
                effect_layer=effect_layer,
                test_layer=test_layer,
            )
        self.put_result("markers", result, token)
        return result

    def network(self, **options):
        from scMM.plugins._network import network

        return network(self, **options)

    def explain_shap(self, **options):
        from scMM.plugins._supervised import explain_shap

        return explain_shap(self, **options)

    def save_latent(self, key):
        from scMM.plugins._supervised import save_latent

        return save_latent(self, key)

    def snapshot_reports(self, preserved=None):
        from .result_catalog import portable_report

        fresh = serialize_reports(
            {name: self.result(name) for name in self.results}, identities=self._result_identities
        )
        return {**portable_report(preserved or {}), **fresh}

    def save_h5ad(self, storage, label, directory, filename, *, reports=None):
        data = self.require_features()
        if (
            Path(filename).name != filename
            or "/" in filename
            or "\\" in filename
            or not filename.lower().endswith(".h5ad")
        ):
            raise ValueError("Use a simple filename ending in .h5ad")
        folder = storage.resolve_output_directory(label, directory)
        folder.mkdir(exist_ok=True)
        target = folder / filename
        if target.exists() or target.is_symlink():
            raise FileExistsError(target)
        if reports is None:
            reports = self.snapshot_reports()
        expected_uns = {
            **data.uns,
            "scmm_workbench": {
                **data.uns["scmm_workbench"],
                "dataset_id": self.dataset_id,
                "revision": self.revision,
                "source": self.source,
                "reports_json": json.dumps(reports, allow_nan=False),
            },
        }
        snapshot = data.copy()
        snapshot.uns["scmm_workbench"] = deepcopy(expected_uns["scmm_workbench"])
        with NamedTemporaryFile(dir=folder, suffix=".h5ad", delete=False) as handle:
            temporary = Path(handle.name)
        try:
            from .data_view_storage import verify_h5ad_snapshot

            snapshot.write_h5ad(temporary)
            verify_h5ad_snapshot(temporary, data, expected_uns=expected_uns)
            target.hardlink_to(temporary)
        finally:
            temporary.unlink(missing_ok=True)
        return target

    def history(self):
        metadata = self.require_features().uns["scmm_workbench"]
        return deepcopy(json.loads(metadata["history_json"]))
