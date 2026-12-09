"""HTTP migration parity, transactional state, task ownership and export boundaries."""

# ruff: noqa: RUF001
import json
import time
from io import StringIO
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from anndata import AnnData, read_h5ad

from tests.support.workflow import get, import_data, operation, raw_samples


def test_inspect_independent_result_is_read_only_and_reports_missing_metadata(workflow):
    data = import_data(workflow)
    before = workflow[-2]()
    response = get(workflow, "/dataset/inspect?root=Output&path=data.h5ad")
    assert response.status_code == 200
    assert (response.json()["cells"], response.json()["features"]) == data.shape
    assert response.json()["missing_group"] is False
    assert workflow[-2]() == before
    assert get(workflow, "/dataset/inspect?root=Output&path=../outside.h5ad").status_code in {
        400,
        403,
        404,
    }
    assert workflow[-2]() == before


def test_plot_scope_does_not_recompute_embedding_or_replace_current_matrix(workflow):
    data = import_data(workflow)
    operation(workflow, "reduce", {"method": "pca", "store_key": "X_scope", "n_components": 2})
    before = workflow[-2]()["project"]["dataset"]
    scope = {"group_key": "group", "groups": ["a"], "sample_key": "sample", "samples": ["s1", "s0"]}
    result = workflow[-1](
        "/analysis/plot", {"kind": "embedding", "options": {"key": "X_scope", "scope": scope}}
    )
    assert result.status_code == 200, result.text
    metadata = result.json()["value"]["layout"]["meta"]
    assert metadata["selected_cells"] == 16 and metadata["total_cells"] == 64
    assert len(pd.read_csv(StringIO(metadata["export_tables"]["coordinates"]))) == 16
    assert workflow[-2]()["project"]["dataset"] == before
    heatmap = workflow[-1](
        "/analysis/plot",
        {
            "kind": "heatmap",
            "options": {"features": ["f0"], "scope": scope, "cluster_columns": False},
        },
    )
    assert heatmap.status_code == 200, heatmap.text
    assert heatmap.json()["value"]["layout"]["meta"]["column_order"] == [
        f"c{i}" for i in [*range(8, 16), *range(8)]
    ]
    unchanged = workflow[-2]()
    invalid = workflow[-1](
        "/analysis/plot",
        {"kind": "heatmap", "options": {"features": ["f0"], "scope": {**scope, "groups": []}}},
    )
    assert invalid.status_code == 400 and workflow[-2]() == unchanged
    exported = pd.read_csv(
        StringIO(get(workflow, "/results/download?kind=matrix").text), index_col=0
    )
    assert exported.shape == (64, 9) and exported.columns[0] == "Label"
    np.testing.assert_allclose(exported.drop(columns="Label"), data.X)


def test_qc_candidate_apply_failure_history_and_complete_reset(workflow):
    data = import_data(workflow)
    before = workflow[-2]()
    qc = get(workflow, "/analysis/qc").json()
    assert qc["cells"]["total"] == 64
    candidate = operation(workflow, "normalize", {"method": "total"}, preview=True)
    assert candidate["workspace"] == before
    assert workflow[-2]() == before
    operation(workflow, "filter", {"min_total": float(np.median(data.X.sum(axis=1)))})
    assert workflow[-2]()["project"]["dataset"]["cells"] < 64
    current = workflow[-2]()
    failure = workflow[-1](
        "/analysis/operation", {"operation": "filter", "options": {"min_total": 1e9}}
    )
    assert failure.status_code == 400
    assert workflow[-2]() == current
    operation(workflow, "normalize", {"method": "total"})
    history = get(workflow, "/analysis").json()["history"]
    assert [row["operation"] for row in history] == ["filter", "normalize"]
    operation(workflow, "reset")
    restored = get(workflow, "/results/download?kind=matrix").text
    np.testing.assert_allclose(
        pd.read_csv(StringIO(restored), index_col=0).drop(columns="Label").to_numpy(), data.X
    )


def test_differential_zero_effect_filters_and_strict_saved_json(workflow):
    data = import_data(workflow)
    data.X[:, 0] = 0
    data.X[32:, 0] = 2
    data.X[:, 1] = 0
    data.X[:, 2] = 3
    data.X[32:, 2] = 4
    data.write_h5ad(workflow[4] / "differential-zeros.h5ad")
    imported = workflow[-1](
        "/dataset/import", {"root": "Output", "path": "differential-zeros.h5ad"}
    )
    assert imported.status_code == 200, imported.text
    groups = {"group_key": "group", "group_a": "a", "group_b": "b"}
    operation(workflow, "differential", groups)
    rows = get(workflow, "/analysis/results/differential?row_filter=single_zero").json()["table"]
    assert rows["total"] == 1
    assert rows["rows"][0]["log2_fold_change"] is None
    assert rows["rows"][0]["test_status"] == "estimated"
    for method in ("ttest", "welch"):
        operation(workflow, "differential", {**groups, "method": method})
        rows = get(workflow, "/analysis/results/differential?row_filter=not_estimable").json()[
            "table"
        ]
        assert rows["total"] == 2
        assert {row["feature_id"] for row in rows["rows"]} == {"f0", "f2"}
        assert all(row["p_value"] is None for row in rows["rows"])
    plotted = workflow[-1]("/analysis/plot", {"kind": "volcano", "options": {}})
    assert plotted.status_code == 200, plotted.text
    assert plotted.json()["value"]["layout"]["meta"]["volcano_excluded"] == {
        "total": 3,
        "missing_effect": 2,
        "missing_fdr": 2,
    }
    assert workflow[-1]("/project/save").status_code == 200
    folder = Path(workflow[-2]()["project"]["path"])
    current = json.loads((folder / "project.json").read_text())["artifacts"]["current"]
    saved = read_h5ad(folder / current).uns["scmm_workbench"]["reports_json"]

    def reject(token):
        pytest.fail(f"Non-standard JSON constant {token}")

    assert "differential" in json.loads(saved, parse_constant=reject)


def test_analysis_plots_results_staleness_and_saved_report_reload(workflow):
    import_data(workflow)
    operation(workflow, "reduce", {"method": "pca", "store_key": "X_pca"})
    operation(workflow, "cluster", {"method": "kmeans", "key": "clusters", "n_clusters": 2})
    current = workflow[-2]()
    failure = workflow[-1](
        "/analysis/operation",
        {"operation": "reduce", "options": {"method": "pca", "store_key": "X_pca"}},
    )
    assert failure.status_code == 400 and workflow[-2]() == current
    operation(workflow, "differential", {"group_key": "group", "group_a": "a", "group_b": "b"})
    operation(workflow, "markers", {"group_key": "clusters"})
    operation(workflow, "network", {"top_features": 5, "min_abs_correlation": 0.2})
    for kind, options in [
        ("embedding", {"key": "X_pca", "color": "feature:f0"}),
        ("volcano", {}),
        ("violin", {"features": ["f0"], "hide_zero": True}),
        ("network_plot", {}),
    ]:
        response = workflow[-1]("/analysis/plot", {"kind": kind, "options": options})
        assert response.status_code == 200, response.text
        assert response.json()["value"]["data"]
    assert (
        get(workflow, "/analysis/results/differential?offset=2&limit=2").json()["table"]["total"]
        == 8
    )
    complete = get(workflow, "/analysis/results/differential?limit=100").json()["table"]["rows"]
    assert (
        get(workflow, "/analysis/results/differential?offset=2&limit=2").json()["table"]["rows"]
        == complete[2:4]
    )
    assert workflow[-1]("/project/save").status_code == 200
    path = workflow[-2]()["project"]["path"]
    assert workflow[-1]("/project/open", {"path": path}).status_code == 200
    assert "differential" in get(workflow, "/analysis").json()["results"]
    assert get(workflow, "/results/download?kind=differential").status_code == 200
    assert workflow[-1]("/analysis/plot", {"kind": "volcano"}).status_code == 200
    operation(workflow, "normalize", {"method": "total"})
    assert get(workflow, "/analysis").json()["embeddings"] == []
    assert get(workflow, "/results/download?kind=differential").status_code == 400
    assert get(workflow, "/results/download?kind=figure&key=volcano").status_code == 400


@pytest.mark.filterwarnings(
    "ignore:The set_(bad|under|over) function will be deprecated:PendingDeprecationWarning:shap.plots.colors._colors"
)
def test_supervised_grouped_cv_shap_and_readonly_reload(workflow):
    import_data(workflow)
    operation(
        workflow,
        "train",
        {
            "label_key": "group",
            "group_key": "subject",
            "model": "lda",
            "cv": 2,
            "test_size": 0.5,
            "calibration_bins": 2,
        },
    )
    result = get(workflow, "/analysis/results/supervised").json()
    audit = result["diagnostics"]["validation_audit"]
    assert audit["validation_mode"] == "grouped"
    assert audit["all_source_support"]["a"] == {"cells": 32, "source_groups": 4}
    before_revision = workflow[-2]()["revision"]
    rejected = workflow[-1](
        "/analysis/operation",
        {"operation": "train", "options": {"label_key": "group", "group_key": "group", "cv": 2}},
    )
    assert rejected.status_code == 400
    assert "每类至少有 3 个来源组" in rejected.json()["error"]["message"]
    assert workflow[-2]()["revision"] == before_revision
    assert (
        get(workflow, "/analysis/results/supervised").json()["diagnostics"]["validation_audit"]
        == audit
    )
    assert set(result["train_obs"]).isdisjoint(result["test_obs"])
    train_groups = {int(name[1:]) // 8 for name in result["train_obs"]}
    test_groups = {int(name[1:]) // 8 for name in result["test_obs"]}
    assert train_groups.isdisjoint(test_groups)
    for kind in ("roc", "pr", "calibration"):
        assert workflow[-1]("/analysis/plot", {"kind": kind}).status_code == 200
    for normalize in (False, True):
        response = workflow[-1](
            "/analysis/plot", {"kind": "confusion", "options": {"normalize": normalize}}
        )
        assert response.status_code == 200, response.text
        figure = response.json()["value"]
        frame = pd.read_csv(
            StringIO(figure["layout"]["meta"]["export_tables"]["row_normalized.csv"]), index_col=0
        )
        np.testing.assert_allclose(frame.sum(axis=1), 1)
    operation(workflow, "save_latent", {"key": "X_latent"})
    assert "X_latent" in get(workflow, "/analysis").json()["embeddings"]
    operation(workflow, "explain_shap", {"max_background": 4, "max_samples": 2})
    assert get(workflow, "/analysis/results/shap").json()["table"]["total"] == 8
    assert workflow[-1]("/project/save").status_code == 200
    path = workflow[-2]()["project"]["path"]
    assert workflow[-1]("/project/open", {"path": path}).status_code == 200
    info = get(workflow, "/analysis").json()
    assert not info["live_results"] and not info["latent_supported"]
    assert workflow[-1]("/analysis/plot", {"kind": "roc"}).status_code == 200
    failure = workflow[-1]("/analysis/operation", {"operation": "explain_shap"})
    assert failure.status_code == 400
    assert get(workflow, "/results/download?kind=supervised").status_code == 200
    reloaded = get(workflow, "/analysis/results/supervised").json()
    assert reloaded["diagnostics"]["validation_audit"] == audit
    downloaded = get(workflow, "/results/download?kind=supervised").json()
    assert downloaded["diagnostics"]["validation_audit"] == audit


def test_export_snapshot_and_shared_recycle_protections(workflow):
    data = import_data(workflow)
    assert workflow[-1]("/project/save").status_code == 200
    response = workflow[-1]("/results/export", {"root": "Output", "filename": "export.h5ad"})
    assert response.status_code == 200, response.text
    np.testing.assert_array_equal(read_h5ad(response.json()["value"]["path"]).X, data.X)
    assert (
        workflow[-1]("/results/export", {"root": "Output", "filename": "export.h5ad"}).status_code
        == 400
    )
    assert (
        workflow[-1](
            "/results/export", {"root": "Output", "filename": "../escape.h5ad"}
        ).status_code
        == 400
    )
    assert get(workflow, "/results/download?kind=snapshot&filename=data.h5ad").content.startswith(
        b"\x89HDF"
    )
    path = workflow[-2]()["project"]["path"]
    assert workflow[-1]("/saved/plan", {"root": "项目结果", "path": path}).status_code == 409
    assert workflow[-1]("/project/close").status_code == 200
    plan = workflow[-1]("/saved/plan", {"root": "项目结果", "path": path})
    assert plan.status_code == 200, plan.text
    assert workflow[-1]("/saved/move", {"token": plan.json()["token"]}).status_code == 200
    trash = get(workflow, "/saved/trash").json()
    assert len(trash) == 1
    assert workflow[-1]("/saved/restore", {"entry": trash[0]["entry"]}).status_code == 200
    assert not get(workflow, "/saved/trash").json()
    assert workflow[-1]("/saved/clear").json() == 0


def test_runtime_detects_unsaved_busy_and_clean_sessions(workflow):
    client, _, manager, *_ = workflow
    assert client.get("/api/v1/runtime").json()["unsaved_workspaces"] == 0
    raw_samples(workflow)
    assert client.get("/api/v1/runtime").json()["unsaved_workspaces"] == 1
    assert workflow[-1]("/project/save").status_code == 200
    assert client.get("/api/v1/runtime").json()["unsaved_workspaces"] == 0
    assert manager.runtime()["busy_workspaces"] == 0


def test_panel_saved_view_compatibility_and_independent_legends(workflow):
    import_data(workflow)
    identity = workflow[1]["X-SCMM-Workspace"]
    manager = workflow[2]
    with manager.access(identity) as workspace:
        workspace.project.views = {
            "settings": {
                "reduction": "pca",
                "embedding_key": "X_old",
                "color": "feature:f1",
                "cv": 2,
            },
            "figures": {
                "roc": json.dumps(
                    {"data": [{"type": "scatter", "x": [0, 1], "y": [0, 1]}], "layout": {}}
                )
            },
        }
        workspace.project.saved_reports = {"supervised": {"diagnostics": {"test_accuracy": 1.0}}}
    info = get(workflow, "/analysis").json()
    assert info["settings"]["reduction"]["store_key"] == "X_old"
    assert info["settings"]["colorSource"] == "feature"
    figure = workflow[-1]("/analysis/plot", {"kind": "roc"}).json()["value"]
    assert isinstance(figure, dict) and figure["data"]
    assert get(workflow, "/analysis/figures/roc").json() == figure
    assert get(workflow, "/analysis").json()["figures"] == ["roc"]
    downloaded = get(workflow, "/results/download?kind=figure&key=roc&filename=roc.json")
    assert downloaded.status_code == 200 and downloaded.json() == figure
    assert (
        workflow[-1](
            "/presentation", {"key": "analysis.roc", "position": "hidden"}, "PUT"
        ).status_code
        == 200
    )
    assert workflow[-2]()["project"]["presentation"] == {"analysis.roc": "hidden"}
    assert workflow[-1]("/project/save").status_code == 200
    path = workflow[-2]()["project"]["path"]
    assert workflow[-1]("/project/open", {"path": path}).status_code == 200
    assert workflow[-2]()["project"]["presentation"] == {"analysis.roc": "hidden"}


def test_qc_stable_total_axis_preserves_precision_zeros_and_file_identity(workflow):
    data = import_data(workflow)
    data.X[0] = 0
    data.obs["source_file"] = ["/a/same.raw"] * 32 + ["/b/same.raw"] * 32
    data.write_h5ad(workflow[4] / "data.h5ad")
    assert (
        workflow[-1]("/dataset/import", {"root": "Output", "path": "data.h5ad"}).status_code == 200
    )
    operation(workflow, "normalize", {"method": "total"})
    result = get(workflow, "/analysis/qc").json()
    assert result["figure"]["layout"]["xaxis"]["range"] == [-0.05, 1.05]
    assert result["figure"]["layout"]["yaxis"]["dtick"] == 1
    traces = result["figure"]["data"]
    assert [t["name"] for t in traces] == ["same.raw（1）", "same.raw（2）"]
    assert {t["customdata"][0][1] for t in traces} == {"/a/same.raw", "/b/same.raw"}
    values = np.array([r["total_intensity"] for r in result["cells"]["rows"]])
    assert values[0] == 0
    np.testing.assert_allclose(values[1:], 1, rtol=0, atol=1e-14)
    exported = pd.read_csv(
        StringIO(get(workflow, "/results/download?kind=qc").text), float_precision="round_trip"
    )["total_intensity"].to_numpy()
    assert np.any(exported[1:] != 1)  # Actual exported totals retain the summation differences.
    operation(workflow, "normalize", {"method": "log"})
    changed = get(workflow, "/analysis/qc").json()
    assert "range" not in changed["figure"]["layout"]["xaxis"]
    assert [r["detected_features"] for r in changed["cells"]["rows"]] == [
        r["detected_features"] for r in result["cells"]["rows"]
    ]


def test_result_browser_latest_snapshot_excludes_baseline_and_caches(workflow):
    import_data(workflow)
    assert workflow[-1]("/project/save").status_code == 200
    view = workflow[-2]()["project"]
    project = workflow[2].store.open(view["path"])
    preview = project.folder / "processing" / "preview-new"
    preview.mkdir()
    AnnData(np.ones((2, 2))).write_h5ad(preview / "data.h5ad")
    response = workflow[0].get(
        "/api/v1/storage/entries", params={"root": "项目结果", "kind": "results"}
    )
    assert response.status_code == 200, response.text
    latest = response.json()["latest"]
    assert latest["role"] == "当前快照"
    assert latest["path"].endswith(project.manifest["artifacts"]["current"])
    assert latest["project_name"] == project.manifest["name"]
    browse = {"root": "项目结果", "kind": "results", "path": view["path"]}
    entries = workflow[0].get("/api/v1/storage/entries", params=browse).json()["entries"]
    assert all(not e["internal"] for e in entries)
    entries = (
        workflow[0]
        .get("/api/v1/storage/entries", params={**browse, "include_internal": True})
        .json()["entries"]
    )
    assert {e["name"] for e in entries} >= {"processing", "snapshots"}
    assert any(e["role"] == "当前快照目录" for e in entries)


def test_latest_export_and_foreign_project_are_classified_without_cross_root_open(workflow):
    import os

    from scMM.application.projects import ProjectStore

    import_data(workflow)
    assert workflow[-1]("/project/save").status_code == 200
    folder = workflow[2].store._folder(workflow[-2]()["project"]["path"])
    export = folder / "exports" / "last-export.h5ad"
    AnnData(np.ones((2, 2))).write_h5ad(export)
    future = time.time() + 60
    os.utime(export, (future, future))
    current = (
        workflow[0]
        .get("/api/v1/storage/entries", params={"root": "项目结果", "kind": "results"})
        .json()
    )
    assert current["latest"]["name"] == "last-export.h5ad"
    assert current["latest"]["role"] == "独立导出 H5AD"
    foreign_store = ProjectStore(workflow[4])
    foreign = foreign_store.create("other environment")
    foreign.workspace.replace(AnnData(np.ones((2, 2))))
    foreign_store.save(foreign)
    listing = (
        workflow[0]
        .get("/api/v1/storage/entries", params={"root": "Output", "kind": "results"})
        .json()
    )
    item = next(e for e in listing["entries"] if e["name"] == foreign.folder.name)
    assert item["project_name"] == "other environment"
    assert item["project_path"] is None
    assert "所属环境" in item["protection"]
    assert workflow[-1]("/project/open", {"path": str(foreign.folder)}).status_code == 403


@pytest.mark.parametrize(
    ("name", "options"),
    [
        ("differential", {"group_key": "group", "group_a": "a", "group_b": "b"}),
        ("markers", {"group_key": "group"}),
        ("network", {"top_features": 5, "min_abs_correlation": 0.2}),
    ],
)
def test_analysis_failed_replacement_retains_complete_precision_export(workflow, name, options):
    import_data(workflow)
    operation(workflow, name, options)
    before = workflow[-2]()
    payload = get(workflow, f"/results/download?kind={name}").content
    with workflow[2].access(workflow[1]["X-SCMM-Workspace"]) as workspace:
        expected = workspace.project.workspace.result(name)["table"].copy()
    exported = pd.read_csv(StringIO(payload.decode()), float_precision="round_trip")
    for column in exported.select_dtypes(include="number"):
        np.testing.assert_array_equal(exported[column].to_numpy(), expected[column].to_numpy())
    failure = workflow[-1](
        "/analysis/operation",
        {"operation": name, "options": {**options, "layer": "missing_layer"}},
    )
    assert failure.status_code == 400
    assert workflow[-2]() == before
    assert get(workflow, f"/results/download?kind={name}").content == payload
    assert workflow[-1]("/project/save").status_code == 200
    path = workflow[-2]()["project"]["path"]
    assert workflow[-1]("/project/open", {"path": path}).status_code == 200
    assert get(workflow, f"/results/download?kind={name}").content == payload


def test_legend_order_persists_independently_of_position(workflow):
    workflow[-1](
        "/presentation", {"key": "example", "position": "hidden"}, "PUT"
    ).raise_for_status()
    workflow[-1](
        "/presentation", {"key": "example", "order": ["B", "A", "B"]}, "PUT"
    ).raise_for_status()
    project = workflow[-2]()["project"]
    assert project["presentation"] == {"example": "hidden"}
    assert project["legend_orders"] == {"example": ["B", "A"]}
    workflow[-1]("/project/save").raise_for_status()
    workflow[-1]("/project/open", {"path": project["path"]}).raise_for_status()
    assert workflow[-2]()["project"]["legend_orders"] == {"example": ["B", "A"]}
    workflow[-1]("/presentation", {"key": "example", "order": []}, "PUT").raise_for_status()
    assert workflow[-2]()["project"]["presentation"]["example"] == "hidden"
    assert workflow[-2]()["project"]["legend_orders"]["example"] == []


def test_retention_advice_is_read_only_and_revision_guarded(workflow):
    _, _, manager, _, _, _, _, current, post = workflow
    before = current()
    project_path = before["project"]["path"]
    manager_state = manager.saved_items()
    snapshot = {str(p): p.read_bytes() for p in Path(project_path).rglob("*") if p.is_file()}
    response = post("/saved/retention", {"root": "项目结果", "path": project_path})
    assert response.status_code == 200, response.text
    advice = response.json()
    assert advice["read_only"] and "token" not in advice
    assert advice["immediate_freed_bytes"] == 0
    assert advice["selected_bytes"] == 0
    policy = post(
        "/saved/retention",
        {
            "root": "项目结果",
            "path": project_path,
            "min_age_days": 30,
            "keep_latest": 2,
        },
    )
    assert policy.status_code == 200, policy.text
    assert policy.json()["policy_parameters"] == {"min_age_days": 30, "keep_latest": 2}
    assert policy.json()["selected_bytes"] == 0  # Open workspace remains protected.
    for key in ("min_age_days", "keep_latest"):
        for value in (-1, True, 1.5, "2"):
            assert (
                post(
                    "/saved/retention",
                    {
                        "root": "项目结果",
                        "path": project_path,
                        key: value,
                    },
                ).status_code
                == 422
            )
    assert current()["revision"] == before["revision"]
    assert snapshot == {
        str(p): p.read_bytes() for p in Path(project_path).rglob("*") if p.is_file()
    }
    assert not manager_state.trash_root.exists()
    assert post("/saved/retention", {"root": "Output", "path": project_path}).status_code == 400
    assert (
        post(
            "/saved/retention", {"root": "项目结果", "path": str(Path(project_path).parent)}
        ).status_code
        == 403
    )
    assert (
        post(
            "/saved/retention",
            {"root": "项目结果", "path": project_path, "revision": before["revision"] + 1},
        ).status_code
        == 409
    )
    assert post("/saved/move", {"token": "retention-advice"}).status_code == 400


def test_automatic_retention_review_tokens_and_effective_policy(workflow):
    client, _, _, _, _, _, _, current, post = workflow
    folder = current()["project"]["path"]
    options = {"root": "项目结果", "path": folder, "keep_latest": 0, "interval_minutes": 1}
    assert post("/saved/retention-policy/enable", {"token": "missing"}).status_code == 400
    assert (
        post("/saved/retention-policy/review", {**options, "keep_latest": None}).status_code == 400
    )
    for value in (True, 0, 1.5, "2", 525601):
        assert (
            post(
                "/saved/retention-policy/review", {**options, "interval_minutes": value}
            ).status_code
            == 422
        )
    before = current()
    response = post("/saved/retention-policy/review", options)
    assert response.status_code == 200, response.text
    review = response.json()
    assert "未来" in review["authorization"] and current() == before
    other = client.post("/api/v1/workspaces").json()["workspace_id"]
    assert (
        client.post(
            "/api/v1/workspace/saved/retention-policy/enable",
            headers={"X-SCMM-Workspace": other},
            json={"revision": 0, "token": review["token"]},
        ).status_code
        == 400
    )
    enabled = post("/saved/retention-policy/enable", {"token": review["token"]})
    assert enabled.status_code == 200, enabled.text
    assert enabled.json()["policy"]["enabled"]
    assert post("/saved/retention-policy/enable", {"token": review["token"]}).status_code == 400
    status = post("/saved/retention-policy/status", {"root": "项目结果", "path": folder}).json()
    assert status["policy"]["options"] == {"keep_latest": 0, "min_age_days": None}
    assert status["policy"]["owner"] == client.app.state.auth.users()[0]["id"]
    disabled = post("/saved/retention-policy/disable", {"root": "项目结果", "path": folder})
    assert disabled.status_code == 200 and not disabled.json()["policy"]["enabled"]
    assert current() == before


def test_live_retention_cycle_blocks_checkpoint_and_can_be_disabled_without_waiting(
    workflow, monkeypatch
):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace

    from scMM.application import retention_cleanup as cleanup
    from scMM.application.recovery import RecoveryStore
    from scMM.application.retention_scheduler import RetentionScheduler

    client, _, manager, _, _, _, _, current, post = workflow
    folder = Path(current()["project"]["path"])
    shared = folder / "processing" / f"shared-{'e' * 64}.npy"
    np.save(shared, np.array([150.123456789]))
    shared.with_suffix(".json").write_text("{}", encoding="utf-8")
    post("/project/close").raise_for_status()
    manager.retention.stop()
    clock = [1000.0]
    manager.retention = RetentionScheduler(manager, client.app.state.auth, clock=lambda: clock[0])
    review = post(
        "/saved/retention-policy/review",
        {"root": "项目结果", "path": str(folder), "keep_latest": 0, "interval_minutes": 1},
    ).json()
    post("/saved/retention-policy/enable", {"token": review["token"]}).raise_for_status()
    copy = cleanup._copy
    entered, release = threading.Event(), threading.Event()

    def slow(source, target):
        entered.set()
        assert release.wait(5)
        copy(source, target)

    monkeypatch.setattr(cleanup, "_copy", slow)
    clock[0] += 60
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(manager.retention.tick)
        try:
            assert entered.wait(5)
            snapshot = client.app.state.monitor.snapshot()
            assert any(
                t["kind"] == "自动保留" and t["status"] == "running" for t in snapshot["tasks"]
            )
            assert snapshot["update_readiness"]["active_tasks"] >= 1
            recovery = RecoveryStore(SimpleNamespace(path=folder.parent.parent / "dev.json"))
            with pytest.raises(ValueError, match="自动保留任务仍在执行"):
                recovery.snapshot(manager)
            disabled = post(
                "/saved/retention-policy/disable", {"root": "项目结果", "path": str(folder)}
            )
            assert disabled.status_code == 200 and not disabled.json()["policy"]["enabled"]
        finally:
            release.set()
        pending.result(timeout=5)
    assert shared.exists() and not manager.saved_items().list_trash()
    assert manager.retention.status(folder)["runs"][0]["status"] == "cancelled"


def test_retention_cleanup_requires_review_token_and_restores_pair(workflow):
    client, _, manager, _, _, _, _, current, post = workflow
    folder = Path(current()["project"]["path"])
    shared = folder / "processing" / f"shared-{'b' * 64}.npy"
    np.save(shared, np.array([150.123456789]))
    shared.with_suffix(".json").write_text('{"input":"test"}')
    expected = (shared.read_bytes(), shared.with_suffix(".json").read_bytes())
    assert post("/project/close").status_code == 200
    before = current()
    options = {"root": "项目结果", "path": str(folder), "keep_latest": 0}
    assert post("/saved/retention-move", {"token": "missing"}).status_code == 400
    assert (
        post("/saved/retention-plan", {"root": "项目结果", "path": str(folder)}).status_code == 400
    )
    response = post("/saved/retention-plan", options)
    assert response.status_code == 200, response.text
    plan = response.json()
    assert len(plan["members"]) == 2 and shared.exists()
    assert current() == before
    assert post("/saved/move", {"token": plan["token"]}).status_code == 400
    assert (
        post(
            "/saved/retention-move", {"token": plan["token"], "revision": before["revision"] + 1}
        ).status_code
        == 409
    )
    other = client.post("/api/v1/workspaces").json()["workspace_id"]
    assert (
        client.post(
            "/api/v1/workspace/saved/retention-move",
            headers={"X-SCMM-Workspace": other},
            json={"revision": 0, "token": plan["token"]},
        ).status_code
        == 400
    )
    moved = post("/saved/retention-move", {"token": plan["token"]})
    assert moved.status_code == 200, moved.text
    assert not shared.exists() and not shared.with_suffix(".json").exists()
    assert post("/saved/retention-move", {"token": plan["token"]}).status_code == 400
    assert current() == before
    entry = moved.json()["entry"]
    assert post("/saved/restore", {"entry": entry}).status_code == 200
    assert (shared.read_bytes(), shared.with_suffix(".json").read_bytes()) == expected
    assert not manager.saved_items().list_trash()


def test_project_opening_and_retention_execution_reservations_exclude_each_other(
    workflow, monkeypatch
):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    _, _, manager, _, _, _, _, current, post = workflow
    folder = Path(current()["project"]["path"])
    post("/project/close").raise_for_status()
    identity = manager.create()["workspace_id"]
    original = manager.store.open
    entered, release = threading.Event(), threading.Event()

    def slow_open(path):
        entered.set()
        assert release.wait(5)
        return original(path)

    monkeypatch.setattr(manager.store, "open", slow_open)
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(manager.open_project, identity, 0, str(folder))
        try:
            assert entered.wait(5)
            with pytest.raises(RuntimeError, match="正在打开"), manager.retention_operation(folder):
                pass
        finally:
            release.set()
        assert pending.result(timeout=5)["project"]["path"] == str(folder)
    assert not manager._project_openings
    manager.close_project(identity, 1)
    with manager.retention_operation(folder), pytest.raises(RuntimeError, match="清理或恢复"):
        manager.open_project(identity, 2, str(folder))
    assert not manager._retention_operations
    assert manager.open_project(identity, 2, str(folder))["project"]["path"] == str(folder)


def test_clustering_parameters_reach_algorithm_and_persist_in_history(workflow):
    data = import_data(workflow)
    options = {
        "method": "dbscan",
        "key": "dbscan_tuned",
        "eps": 0.001,
        "min_samples": 2,
        "metric": "manhattan",
    }
    operation(workflow, "cluster", options)
    with workflow[2].access(workflow[1]["X-SCMM-Workspace"]) as browser:
        project = browser.project
    assert set(project.workspace.data.obs["dbscan_tuned"].astype(str)) == {"-1"}
    assert project.workspace.history()[-1]["parameters"]["effective_parameters"] == {
        "eps": 0.001,
        "min_samples": 2,
        "metric": "manhattan",
    }
    before = workflow[-2]()["revision"]
    invalid = workflow[-1](
        "/analysis/operation",
        {"operation": "cluster", "options": {**options, "key": "bad", "eps": -1}},
    )
    assert invalid.status_code == 422
    assert workflow[-2]()["revision"] == before
    assert "bad" not in project.workspace.data.obs
    assert workflow[-1]("/project/save").status_code == 200
    path = workflow[-2]()["project"]["path"]
    assert workflow[-1]("/project/open", {"path": path}).status_code == 200
    with workflow[2].access(workflow[1]["X-SCMM-Workspace"]) as browser:
        reloaded = browser.project
    assert reloaded.workspace.history()[-1]["parameters"]["effective_parameters"]["eps"] == 0.001
    np.testing.assert_array_equal(reloaded.workspace.data.X, data.X)


def test_feature_scatter_reload_export_staleness_and_metadata_dependencies(workflow):
    data = import_data(workflow)
    options = {"feature_a": "f0", "feature_b": "f1", "color_key": "group", "regression": True}
    response = workflow[-1]("/analysis/plot", {"kind": "feature_scatter", "options": options})
    assert response.status_code == 200, response.text
    figure = response.json()["value"]
    assert figure["layout"]["meta"]["regression"]["n_cells"] == 64
    assert workflow[-1]("/project/save").status_code == 200
    path = workflow[-2]()["project"]["path"]
    assert workflow[-1]("/project/open", {"path": path}).status_code == 200
    saved = get(workflow, "/analysis/figures/feature_scatter").json()
    assert saved["layout"]["meta"]["regression"] == figure["layout"]["meta"]["regression"]
    assert (
        workflow[0]
        .post("/api/v1/workspace/figures/data", headers=workflow[1], json={"figure": saved})
        .status_code
        == 200
    )
    before = workflow[-2]()["revision"]
    bad = workflow[-1](
        "/analysis/plot",
        {"kind": "feature_scatter", "options": {**options, "feature_a": "150.0001"}},
    )
    assert bad.status_code == 400 and workflow[-2]()["revision"] == before
    samples = workflow[-2]()["project"]["manifest"]["samples"]
    edits = [
        {key: sample[key] for key in ("id", "name", "group", "subject", "batch")}
        for sample in samples
    ]
    edits[0]["batch"] = "unrelated-change"
    assert workflow[-1]("/samples", {"samples": edits}, "PATCH").status_code == 200
    assert get(workflow, "/analysis/figures/feature_scatter").status_code == 200
    edits[0]["group"] = "different"
    assert workflow[-1]("/samples", {"samples": edits}, "PATCH").status_code == 200
    assert get(workflow, "/analysis/figures/feature_scatter").status_code == 400
    assert (
        workflow[-1]("/analysis/plot", {"kind": "feature_scatter", "options": options}).status_code
        == 200
    )
    fresh = get(workflow, "/analysis/figures/feature_scatter").json()
    operation(workflow, "normalize", {"method": "total"})
    assert get(workflow, "/analysis/figures/feature_scatter").status_code == 400
    assert (
        workflow[0]
        .post("/api/v1/workspace/figures/data", headers=workflow[1], json={"figure": fresh})
        .status_code
        == 400
    )
    assert data.shape == (64, 8)


def test_preprocessing_options_precision_history_and_roundtrip(workflow):
    import_data(workflow)
    operation(workflow, "normalize", {"method": "total", "scale": 100.0})
    matrix = pd.read_csv(StringIO(get(workflow, "/results/download?kind=matrix").text), index_col=0)
    assert matrix.columns[0] == "Label"
    np.testing.assert_allclose(matrix.drop(columns="Label").sum(axis=1), 100)
    current = workflow[-2]()
    for options in (
        {"method": "total", "scale": -1},
        {"method": "max", "axis": True},
        {"method": "total", "unknown": 1},
    ):
        response = workflow[-1](
            "/analysis/operation", {"operation": "normalize", "options": options}
        )
        assert response.status_code == 422
        assert workflow[-2]() == current
    response = workflow[-1](
        "/analysis/operation", {"operation": "remove_outliers", "options": {"max_samples": "2bad"}}
    )
    assert response.status_code == 400
    assert workflow[-2]() == current
    operation(workflow, "impute", {"method": "most_frequent"})
    operation(
        workflow,
        "remove_outliers",
        {"n_estimators": 11, "max_samples": "0.5", "max_features": "1.0", "random_state": 3},
    )
    expected = get(workflow, "/analysis").json()["history"]
    assert expected[-1]["parameters"]["effective_parameters"]["max_features"] == 1.0
    path = workflow[-2]()["project"]["path"]
    assert workflow[-1]("/project/save", {}).status_code == 200
    assert workflow[-1]("/project/open", {"path": path}).status_code == 200
    assert get(workflow, "/analysis").json()["history"] == expected


def test_feature_embedding_exact_features_saved_export_and_matrix_staleness(workflow):
    import_data(workflow)
    options = {"features": ["f0", "f1", "f2", "f3"], "metric": "euclidean", "random_state": 19}
    response = workflow[-1]("/analysis/plot", {"kind": "feature_embedding", "options": options})
    assert response.status_code == 200, response.text
    figure = response.json()["value"]
    assert figure["layout"]["meta"]["effective_parameters"]["n_features"] == 4
    assert workflow[-1]("/project/save").status_code == 200
    path = workflow[-2]()["project"]["path"]
    assert workflow[-1]("/project/open", {"path": path}).status_code == 200
    saved = get(workflow, "/analysis/figures/feature_embedding").json()
    assert saved["layout"]["meta"]["export_tables"] == figure["layout"]["meta"]["export_tables"]
    assert (
        workflow[0]
        .post("/api/v1/workspace/figures/data", headers=workflow[1], json={"figure": saved})
        .status_code
        == 200
    )
    operation(workflow, "normalize", {"method": "total"})
    assert "feature_embedding" not in get(workflow, "/analysis").json()["figures"]
    assert (
        workflow[0]
        .post("/api/v1/workspace/figures/data", headers=workflow[1], json={"figure": saved})
        .status_code
        != 200
    )


def test_subset_preview_apply_save_reopen_and_reset(workflow):
    data = import_data(workflow)
    ids = list(data.obs_names[[4, 1, 0]])
    options = {"cell_ids": ids, "feature_ids": ["f3", "f0"]}
    before = workflow[-2]()
    preview = operation(workflow, "subset", options, preview=True)
    assert preview["value"]["impact"][:2] == [
        {"object": "细胞", "before": 64, "after": 3},
        {"object": "特征", "before": 8, "after": 2},
    ]
    assert workflow[-2]() == before
    for invalid in ({"feature_ids": ["missing"]}, {"cell_ids": [ids[0], ids[0]]}, {}):
        assert (
            workflow[-1](
                "/analysis/operation", {"operation": "subset", "options": invalid}
            ).status_code
            == 400
        )
        assert workflow[-2]() == before
    operation(workflow, "subset", options)
    frame = pd.read_csv(StringIO(get(workflow, "/results/download?kind=matrix").text), index_col=0)
    assert frame.index.tolist() == ids and frame.columns.tolist() == ["Label", "f3", "f0"]
    np.testing.assert_array_equal(frame.drop(columns="Label").to_numpy(), data[ids, ["f3", "f0"]].X)
    assert workflow[-1]("/project/save").status_code == 200
    path = workflow[-2]()["project"]["path"]
    assert workflow[-1]("/project/open", {"path": path}).status_code == 200
    assert workflow[-2]()["project"]["dataset"]["cells"] == 3
    operation(workflow, "reset")
    assert workflow[-2]()["project"]["dataset"]["cells"] == 64
    assert workflow[-2]()["project"]["dataset"]["features"] == 8


def test_stability_plot_saved_full_tables_and_metadata_dependency(workflow):
    import_data(workflow)
    options = {"source_key": "sample", "feature": "f0", "time_kind": "stored_order", "bins": 4}
    response = workflow[-1]("/analysis/plot", {"kind": "stability", "options": options})
    assert response.status_code == 200, response.text
    figure = response.json()["value"]
    assert figure["layout"]["yaxis"]["tickformat"] == ".1e"
    assert figure["layout"]["yaxis2"]["tickformat"] == "d"
    cells = pd.read_csv(StringIO(figure["layout"]["meta"]["export_tables"]["cells.csv"]))
    assert len(cells) == 64 and cells.included.all()
    assert workflow[-1]("/project/save").status_code == 200
    path = workflow[-2]()["project"]["path"]
    assert workflow[-1]("/project/open", {"path": path}).status_code == 200
    saved = get(workflow, "/analysis/figures/stability").json()
    assert saved["layout"]["meta"]["export_tables"] == figure["layout"]["meta"]["export_tables"]
    assert (
        workflow[0]
        .post("/api/v1/workspace/figures/data", headers=workflow[1], json={"figure": saved})
        .status_code
        == 200
    )
    samples = workflow[-2]()["project"]["manifest"]["samples"]
    edits = [
        {key: sample[key] for key in ("id", "name", "group", "subject", "batch")}
        for sample in samples
    ]
    edits[0]["batch"] = "unrelated-qc"
    assert workflow[-1]("/samples", {"samples": edits}, "PATCH").status_code == 200
    assert get(workflow, "/analysis/figures/stability").status_code == 200
    edits[0]["name"] = "renamed-source"
    assert workflow[-1]("/samples", {"samples": edits}, "PATCH").status_code == 200
    assert get(workflow, "/analysis/figures/stability").status_code == 400
    assert (
        workflow[-1]("/analysis/plot", {"kind": "stability", "options": options}).status_code == 200
    )
    operation(workflow, "normalize", {"method": "total"})
    assert "stability" not in get(workflow, "/analysis").json()["figures"]


def test_current_quality_pdf_and_report_archive_are_read_only_and_revision_bound(
    workflow, monkeypatch
):
    import io
    import zipfile

    def request(path, **params):
        return workflow[0].get(f"/api/v1/workspace{path}", headers=workflow[1], params=params)

    data = import_data(workflow)
    token = request("/analysis").json()["token"]
    before = workflow[-2]()
    response = request(
        "/results/download",
        kind="quality_pdf",
        key=json.dumps(token),
        filename="中文QC.pdf",
    )
    assert response.status_code == 200, response.text[:100] if response.status_code != 200 else ""
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF-")
    assert workflow[-2]() == before
    assert request("/results/download", kind="quality_pdf", key="").status_code == 400
    assert (
        request(
            "/results/download", kind="quality_pdf", key=json.dumps([token[0], True])
        ).status_code
        == 400
    )
    operation(workflow, "reduce", {"method": "pca", "store_key": "X_pca", "n_components": 3})
    operation(workflow, "differential", {"group_key": "group", "group_a": "a", "group_b": "b"})
    operation(workflow, "network", {"min_abs_correlation": 0.0, "top_features": 8})
    assert (
        workflow[-1](
            "/analysis/plot",
            {"kind": "feature_scatter", "options": {"feature_a": "f0", "feature_b": "f1"}},
        ).status_code
        == 200
    )
    token = request("/analysis").json()["token"]
    before = workflow[-2]()
    bundle = request(
        "/results/download", kind="report_zip", key=json.dumps(token), filename="报告.zip"
    )
    assert bundle.status_code == 200
    with zipfile.ZipFile(io.BytesIO(bundle.content)) as archive:
        meta = json.loads(archive.read("metadata.json"))
        assert meta["dataset_id"] == token[0] and meta["dataset_revision"] == token[1]
        assert meta["unsaved"] is True and meta["matrix"] == "current X"
        assert meta["available_results"] == ["differential", "network"]
        assert "results/network_correlation.csv" in archive.namelist()
        assert len(json.loads(archive.read("results.json"))["network"]["nodes"]) == 8
        figure_files = meta["figures"]["feature_scatter"]
        graph_cells = pd.read_csv(io.BytesIO(archive.read(figure_files["tables"]["cells.csv"])))
        assert len(graph_cells) == 64
        assert archive.read(figure_files["file"]).startswith(b"{")
        embedding = pd.read_csv(
            io.BytesIO(archive.read(meta["embeddings"]["X_pca"]["file"])), index_col=0
        )
        assert embedding.shape == (64, 3) and embedding.index.tolist() == data.obs_names.tolist()
        table = pd.read_csv(io.BytesIO(archive.read("results/differential.csv")))
        assert len(table) == 8
        assert not any(
            name.endswith((".pkl", ".pickle", ".skops", ".h5ad")) for name in archive.namelist()
        )
    assert workflow[-2]() == before
    assert workflow[-1]("/project/save").status_code == 200
    path = workflow[-2]()["project"]["path"]
    assert workflow[-1]("/project/open", {"path": path}).status_code == 200
    assert request("/results/download", kind="report_zip", key=json.dumps(token)).status_code == 400
    new_token = request("/analysis").json()["token"]
    reopened = request("/results/download", kind="report_zip", key=json.dumps(new_token))
    with zipfile.ZipFile(io.BytesIO(reopened.content)) as archive:
        assert json.loads(archive.read("metadata.json"))["unsaved"] is False
        assert "results/differential.csv" in archive.namelist()
    operation(workflow, "normalize", {"method": "total"})
    assert (
        request("/results/download", kind="report_zip", key=json.dumps(new_token)).status_code
        == 400
    )
    final_token = request("/analysis").json()["token"]
    clean = request("/results/download", kind="report_zip", key=json.dumps(final_token))
    with zipfile.ZipFile(io.BytesIO(clean.content)) as archive:
        assert json.loads(archive.read("results.json")) == {}
        assert json.loads(archive.read("metadata.json"))["embeddings"] == {}
    from scMM.application import reporting

    def fail(*_args, **_kwargs):
        raise ValueError("synthetic report export failure")

    monkeypatch.setattr(reporting, "quality_report_bytes", fail)
    before = workflow[-2]()
    assert (
        request("/results/download", kind="quality_pdf", key=json.dumps(final_token)).status_code
        == 400
    )
    assert workflow[-2]() == before


@pytest.mark.parametrize(
    "params",
    [{"solver": "lbfgs", "penalty": "l1"}, {"C": 0}, {"fit_intercept": 1}, {"unknown": "value"}],
)
def test_invalid_model_parameters_preserve_fitted_result(workflow, params):
    import_data(workflow)
    operation(workflow, "train", {"label_key": "group", "model": "lda", "cv": 2})
    before = workflow[-2]()
    report = get(workflow, "/analysis/results/supervised").json()
    response = workflow[-1](
        "/analysis/operation",
        {
            "operation": "train",
            "options": {"label_key": "group", "model": "logistic", "model_params": params},
        },
    )
    assert response.status_code == 422
    assert workflow[-2]() == before
    assert get(workflow, "/analysis/results/supervised").json() == report


def test_network_catalog_roundtrip_preserves_full_matrix_and_can_redraw(workflow):
    from io import BytesIO
    from zipfile import ZipFile

    import_data(workflow)
    operation(workflow, "network", {"min_abs_correlation": 0.99, "top_features": 4})
    current = workflow[-2]()
    with workflow[2].access(workflow[1]["X-SCMM-Workspace"]) as workspace:
        expected = workspace.project.workspace.result("network")["correlation"].copy()
    assert workflow[-1]("/project/save").status_code == 200
    path = workflow[-2]()["project"]["path"]
    assert workflow[-1]("/project/open", {"path": path}).status_code == 200
    with workflow[2].access(workflow[1]["X-SCMM-Workspace"]) as workspace:
        restored = workflow[2].result_value(workspace.project, "network")
        pd.testing.assert_frame_equal(restored["correlation"], expected)
        token = list(workspace.project.workspace.token)
    drawn = workflow[-1]("/analysis/plot", {"kind": "network_plot", "options": {}})
    assert drawn.status_code == 200, drawn.text
    archive = get(workflow, "/results/download?kind=report_zip&key=" + json.dumps(token))
    assert archive.status_code == 200
    with ZipFile(BytesIO(archive.content)) as z:
        names = [name for name in z.namelist() if "correlation" in name]
        assert names
    assert current["project"]["dataset"]["cells"] == workflow[-2]()["project"]["dataset"]["cells"]


def test_retraining_invalidates_every_shap_plot_variant(workflow):
    import_data(workflow)
    operation(workflow, "train", {"label_key": "group", "model": "lda", "cv": 2})
    keys = ("shap_plot", "shap_beeswarm", "shap_waterfall", "shap_dependence")
    with workflow[2].access(workflow[1]["X-SCMM-Workspace"]) as workspace:
        workspace.project.views["figures"] = {name: {"data": [], "layout": {}} for name in keys}
        workspace.project.saved_reports["shap"] = {"table": []}
    operation(workflow, "train", {"label_key": "group", "model": "lda", "cv": 2})
    with workflow[2].access(workflow[1]["X-SCMM-Workspace"]) as workspace:
        assert not set(keys) & workspace.project.views["figures"].keys()
        assert "shap" not in workspace.project.saved_reports


def test_editing_excluded_source_updates_baseline_without_invalidating_current_reports(workflow):
    data = import_data(workflow)
    cells = data.obs_names[data.obs["sample"] != "s7"].tolist()
    operation(workflow, "subset", {"cell_ids": cells})
    operation(workflow, "differential", {"group_key": "group", "group_a": "a", "group_b": "b"})
    plotted = workflow[-1]("/analysis/plot", {"kind": "volcano", "options": {}})
    assert plotted.status_code == 200
    before = get(workflow, "/results/download?kind=differential").content
    assert workflow[-1]("/project/save").status_code == 200
    path = workflow[-2]()["project"]["path"]
    assert workflow[-1]("/project/open", {"path": path}).status_code == 200
    identity = workflow[1]["X-SCMM-Workspace"]
    with workflow[2].access(identity) as workspace:
        observations = workspace.project.workspace.data.obs.copy()
    sample = next(s for s in workflow[-2]()["project"]["manifest"]["samples"] if s["name"] == "s7")
    edit = {key: sample[key] for key in ("id", "name", "group", "subject", "batch")}
    edit["group"] = "excluded-new"
    response = workflow[-1]("/samples", {"samples": [edit]}, method="PATCH")
    assert response.status_code == 200, response.text
    assert get(workflow, "/results/download?kind=differential").content == before
    with workflow[2].access(identity) as workspace:
        state = workspace.project.workspace
        pd.testing.assert_frame_equal(state.data.obs, observations)
        assert (
            state._original.obs.loc[data.obs_names[data.obs["sample"] == "s7"], "group"]
            .eq("excluded-new")
            .all()
        )
        assert workspace.project.report_token == state.token
    figure = get(workflow, "/analysis/figures/volcano").json()
    exported = workflow[0].post(
        "/api/v1/workspace/figures/data", headers=workflow[1], json={"figure": figure}
    )
    assert exported.status_code == 200


def test_readonly_latent_label_edit_removes_coordinates_split_and_cached_plot(workflow):
    import_data(workflow)
    operation(workflow, "reduce", {"method": "pca", "store_key": "X_independent"})
    operation(
        workflow,
        "train",
        {"label_key": "group", "group_key": "subject", "model": "lda", "cv": 2, "test_size": 0.5},
    )
    operation(workflow, "save_latent", {"key": "X_latent"})
    assert (
        workflow[-1](
            "/analysis/plot",
            {"kind": "embedding", "options": {"key": "X_latent", "dimensions": [1, 0]}},
        ).status_code
        == 200
    )
    assert workflow[-1]("/project/save").status_code == 200
    path = workflow[-2]()["project"]["path"]
    assert workflow[-1]("/project/open", {"path": path}).status_code == 200
    sample = workflow[-2]()["project"]["manifest"]["samples"][0]
    edit = {key: sample[key] for key in ("id", "name", "group", "subject", "batch")}
    edit["group"] = "new-label"
    response = workflow[-1]("/samples", {"samples": [edit]}, method="PATCH")
    assert response.status_code == 200, response.text
    info = get(workflow, "/analysis").json()
    assert "X_latent" not in info["embeddings"] and "X_independent" in info["embeddings"]
    assert "X_latent_split" not in info["observations"]
    assert get(workflow, "/analysis/figures/embedding").status_code == 400
    assert get(workflow, "/results/download?kind=supervised").status_code == 400


def test_readonly_model_figures_export_after_reopen_and_confusion_needs_no_model(workflow):
    from io import BytesIO
    from zipfile import ZipFile

    import_data(workflow)
    operation(workflow, "train", {"label_key": "group", "model": "lda", "cv": 2})
    for kind in ("roc", "pr", "calibration", "confusion"):
        assert workflow[-1]("/analysis/plot", {"kind": kind, "options": {}}).status_code == 200
    counts = np.asarray(
        get(workflow, "/analysis/results/supervised").json()["diagnostics"]["confusion_matrix"]
    )
    assert workflow[-1]("/project/save").status_code == 200
    path = workflow[-2]()["project"]["path"]
    assert workflow[-1]("/project/open", {"path": path}).status_code == 200
    for kind in ("roc", "pr", "calibration"):
        figure = workflow[-1]("/analysis/plot", {"kind": kind, "options": {}}).json()["value"]
        assert (
            workflow[0]
            .post("/api/v1/workspace/figures/data", headers=workflow[1], json={"figure": figure})
            .status_code
            == 200
        )
    result = workflow[-1]("/analysis/plot", {"kind": "confusion", "options": {"normalize": True}})
    assert result.status_code == 200, result.text
    from io import StringIO

    tables = result.json()["value"]["layout"]["meta"]["export_tables"]
    restored = pd.read_csv(StringIO(tables["counts.csv"]), index_col=0)
    np.testing.assert_array_equal(restored, counts)
    token = get(workflow, "/analysis").json()["token"]
    archive = get(workflow, "/results/download?kind=report_zip&key=" + json.dumps(token))
    assert archive.status_code == 200
    with ZipFile(BytesIO(archive.content)) as bundle:
        metadata = json.loads(bundle.read("metadata.json"))
        assert not metadata["omitted_figures"]


def test_graph_result_identity_rejects_same_matrix_retraining_and_isolates_preview(workflow):
    import_data(workflow)
    operation(workflow, "train", {"label_key": "group", "model": "lda", "cv": 2})
    figure = workflow[-1]("/analysis/plot", {"kind": "roc", "options": {}}).json()["value"]
    identity = figure["layout"]["meta"]["result_identity"]
    token = figure["layout"]["meta"]["dataset_token"]
    operation(workflow, "normalize", {"method": "total"}, preview=True)
    assert (
        workflow[0]
        .post("/api/v1/workspace/figures/data", headers=workflow[1], json={"figure": figure})
        .status_code
        == 200
    )
    with workflow[2].access(workflow[1]["X-SCMM-Workspace"]) as workspace:
        assert workspace.project.workspace._result_identities["supervised"] == identity
        assert list(workspace.project.workspace.token) == token
    operation(workflow, "train", {"label_key": "group", "model": "logistic", "cv": 2})
    with workflow[2].access(workflow[1]["X-SCMM-Workspace"]) as workspace:
        assert workspace.project.workspace._result_identities["supervised"] != identity
        assert list(workspace.project.workspace.token) == token
    assert (
        workflow[0]
        .post("/api/v1/workspace/figures/data", headers=workflow[1], json={"figure": figure})
        .status_code
        == 400
    )

    for route, payload in (
        ("check", {"metadata": figure["layout"]["meta"]}),
        (
            "pdf",
            {
                "svg": '<svg xmlns="http://www.w3.org/2000/svg"/>',
                "width_mm": 89,
                "height_mm": 65,
                "identity": figure["layout"]["meta"],
            },
        ),
    ):
        response = workflow[0].post(
            "/api/v1/workspace/figures/" + route, headers=workflow[1], json=payload
        )
        assert response.status_code == 400, response.text
        assert "计算结果已改变" in response.text


def test_qc_preview_identifies_candidate_and_expires_with_input(workflow):
    import_data(workflow)
    response = operation(workflow, "normalize", {"method": "total"}, preview=True)
    # A candidate is downloadable while its input is current, but is never labelled current data.
    view = response["value"]["qc"]
    figure = view["figure"]
    metadata = figure["layout"]["meta"]
    assert metadata["matrix_status"] == "preview"
    assert metadata["preview_of"]["operation"] == "normalize"
    assert "unapplied preview" in figure["layout"]["title"]["text"]

    def check():
        return workflow[0].post(
            "/api/v1/workspace/figures/check", headers=workflow[1], json={"metadata": metadata}
        )

    assert check().status_code == 204
    operation(workflow, "normalize", {"method": "total"})
    assert check().status_code == 400


def test_readonly_graph_result_identity_survives_repeated_project_saves(workflow):
    import_data(workflow)
    operation(workflow, "train", {"label_key": "group", "model": "lda", "cv": 2})
    created = workflow[-1]("/analysis/plot", {"kind": "roc", "options": {}}).json()["value"]
    identity = created["layout"]["meta"]["result_identity"]
    for _ in range(2):
        assert workflow[-1]("/project/save").status_code == 200
        path = workflow[-2]()["project"]["path"]
        assert workflow[-1]("/project/open", {"path": path}).status_code == 200
        figure = get(workflow, "/analysis/figures/roc").json()
        assert figure["layout"]["meta"]["result_identity"] == identity
        assert (
            workflow[0]
            .post("/api/v1/workspace/figures/data", headers=workflow[1], json={"figure": figure})
            .status_code
            == 200
        )


def test_matrix_download_sample_labels_precision_and_readonly(workflow):
    data = import_data(workflow)
    current = workflow[-2]()
    info = get(workflow, "/results/matrix?source=current").json()
    assert info["available"] and info["cells"] == data.n_obs
    # Use the fixture command helper: revision checking remains active for read-only POSTs.
    response = workflow[-1]("/results/matrix/download", {"source": "current", "labels": {}})
    assert response.status_code == 200, response.text
    frame = pd.read_csv(StringIO(response.text), float_precision="round_trip")
    assert list(frame) == ["Sample", "Label", *data.var_names]
    assert frame.Label.tolist() == data.obs["sample"].tolist()
    np.testing.assert_array_equal(frame.iloc[:, 2:].to_numpy(), data.X)
    labels = {s["id"]: "Combined" for s in info["samples"]}
    response = workflow[-1]("/results/matrix/download", {"source": "current", "labels": labels})
    assert set(pd.read_csv(StringIO(response.text)).Label) == {"Combined"}
    assert workflow[-2]() == current
    for invalid in ({"unknown": "A"}, {info["samples"][0]["id"]: " "}):
        assert (
            workflow[-1](
                "/results/matrix/download", {"source": "current", "labels": invalid}
            ).status_code
            == 400
        )
    assert not get(workflow, "/results/matrix?source=extracted").json()["available"]
    stale = workflow[-1]("/results/matrix/download", {"revision": 0, "source": "current"})
    assert stale.status_code == 409
    operation(workflow, "normalize", {"method": "total", "scale": 100})
    processed = workflow[-1]("/results/matrix/download", {"source": "current"})
    values = pd.read_csv(StringIO(processed.text)).iloc[:, 2:].to_numpy()
    np.testing.assert_allclose(values.sum(axis=1), 100)


def test_matrix_quick_preview_ranks_before_sampling_and_orders_by_mass(workflow):
    from anndata import AnnData
    from scipy.sparse import csr_matrix

    values = np.outer(np.arange(1.0, 32), np.arange(1.0, 26))
    mz = np.arange(240.0, 215.0, -1)
    data = AnnData(
        csr_matrix(values),
        obs=pd.DataFrame({"sample": "s1", "group": "sample"}, index=[f"c{i}" for i in range(31)]),
        var=pd.DataFrame({"mz": mz}, index=[f"f{i}" for i in range(25)]),
    )
    data.write_h5ad(workflow[4] / "matrix-preview.h5ad")
    post = workflow[-1]
    assert post("/dataset/import", {"root": "Output", "path": "matrix-preview.h5ad"}).is_success

    def preview(mode):
        response = post("/results/matrix/download", {"source": "current", "preview": mode})
        assert response.is_success, response.text
        return pd.read_csv(StringIO(response.text))

    strongest = preview("strongest")
    assert list(strongest) == ["Sample", "Label", *data.var_names[24:4:-1]]
    assert strongest.Sample.to_list() == list(data.obs_names[30:10:-1])
    assert preview("first").Sample.to_list() == list(data.obs_names[:20])
    random = preview("random")
    assert random.Sample.nunique() == 20
    assert random.equals(preview("random"))
    np.testing.assert_array_equal(strongest.iloc[:, 2:].to_numpy(), values[30:10:-1, 24:4:-1])
    full = post("/results/matrix/download", {"source": "current"})
    assert pd.read_csv(StringIO(full.text)).shape == (31, 27)


@pytest.mark.parametrize("sparse", [False, True])
def test_matrix_preview_ranks_finite_values_even_when_a_peak_has_missing_cells(sparse):
    from anndata import AnnData
    from scipy.sparse import csr_matrix

    from scMM.application.matrix_export import preview_indices

    values = np.zeros((21, 21))
    values[20, 20] = 100
    values[0, 20] = values[20, 0] = np.nan
    data = AnnData(csr_matrix(values) if sparse else values)
    rows, cols = preview_indices(data, "strongest")
    assert rows[0] == 20 and 20 in cols
