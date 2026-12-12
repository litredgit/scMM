"""HTTP annotation parity, review atomicity and project round trips."""

from io import StringIO

import numpy as np
import pandas as pd
import pytest

from scMM.util.lipid_annotation import STORAGE_KEY, annotation_store
from tests.support.lipids import options, sdf_record, synthetic_data, write_annotation_acquisition
from tests.support.workflow import get


def setup_lipids(workflow, monkeypatch):
    root = workflow[4] / "database"
    root.mkdir()
    (root / "test.sdf").write_text(sdf_record() + sdf_record("LMGP01010002", name="Synthetic B"))
    monkeypatch.setenv("SCMM_LIPID_DATABASE_DIR", str(root))
    data = synthetic_data(duplicate=True)
    data.obs["group"] = data.obs["sample"].astype(str)
    data.write_h5ad(workflow[4] / "lipid.h5ad")
    workflow[-1]("/dataset/import", {"root": "Output", "path": "lipid.h5ad"}).raise_for_status()
    return data


def run_lipids(workflow, **overrides):
    response = workflow[-1]("/lipids/run", {"options": {**options(), **overrides}})
    assert response.status_code == 200, response.text
    return get(workflow, "/lipids").json()["active"]


def test_unknown_import_origin_is_not_offered_or_accepted_after_reset(workflow, monkeypatch):
    from scMM.util.intensity import PROVENANCE_KEY

    data = setup_lipids(workflow, monkeypatch)
    del data.uns[PROVENANCE_KEY]
    data.write_h5ad(workflow[4] / "unknown.h5ad")
    post = workflow[-1]
    post("/dataset/import", {"root": "Output", "path": "unknown.h5ad"}).raise_for_status()
    for reopen in (False, True):
        if reopen:
            post("/project/save").raise_for_status()
            path = workflow[-2]()["project"]["path"]
            post("/project/open", {"path": path}).raise_for_status()
        post("/analysis/operation", {"operation": "reset", "options": {}}).raise_for_status()
        summary = get(workflow, "/lipids").json()
        assert summary["layers"] == [] and summary["molecule_layers"] == []
        response = post("/lipids/run", {"options": options()})
        assert response.status_code == 400
        assert "来源未知" in response.text


def query(workflow, version, **kwargs):
    response = workflow[-1]("/lipids/query", {"version": version, **kwargs})
    assert response.status_code == 200, response.text
    return response.json()


def test_candidate_composition_binds_active_version(workflow, monkeypatch):
    import json
    from io import BytesIO
    from zipfile import ZipFile

    setup_lipids(workflow, monkeypatch)
    version = run_lipids(workflow)
    post = workflow[-1]
    response = post(
        "/analysis/plot",
        {
            "kind": "set_comparison",
            "options": {
                "group_key": "group",
                "groups": ["a", "b"],
                "entity": "candidate",
                "composition": True,
            },
        },
    )
    response.raise_for_status()
    figure = response.json()["value"]
    meta = figure["layout"]["meta"]
    assert meta["candidate_annotation_version"] == version
    assert "Glycerophosphocholines" in meta["export_tables"]["composition"]

    def export():
        return workflow[0].post(
            "/api/v1/workspace/figures/data", headers=workflow[1], json={"figure": figure}
        )

    def check_figure():
        return workflow[0].post(
            "/api/v1/workspace/figures/check",
            headers=workflow[1],
            json={
                "metadata": {
                    "dataset_token": meta["dataset_token"],
                    "candidate_annotation_version": meta["candidate_annotation_version"],
                }
            },
        )

    def pdf_figure():
        return workflow[0].post(
            "/api/v1/workspace/figures/pdf",
            headers=workflow[1],
            json={
                "svg": '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"></svg>',
                "identity": {
                    "dataset_token": meta["dataset_token"],
                    "candidate_annotation_version": meta["candidate_annotation_version"],
                },
            },
        )

    assert get(workflow, "/analysis/figures/set_comparison").status_code == 200
    assert export().status_code == 200
    assert check_figure().status_code == 204
    assert pdf_figure().status_code == 200
    assert "set_comparison" in get(workflow, "/analysis").json()["figures"]
    assert (
        workflow[0]
        .get(
            "/api/v1/workspace/results/download?kind=figure&key=set_comparison",
            headers=workflow[1],
        )
        .status_code
        == 200
    )

    post("/lipids/activate", {"version": ""}).raise_for_status()
    assert get(workflow, "/analysis/figures/set_comparison").status_code == 400
    assert export().status_code == 400
    assert check_figure().status_code == 400
    assert pdf_figure().status_code == 400
    assert "set_comparison" not in get(workflow, "/analysis").json()["figures"]
    assert (
        workflow[0]
        .get(
            "/api/v1/workspace/results/download?kind=figure&key=set_comparison",
            headers=workflow[1],
        )
        .status_code
        == 400
    )
    report_zip = workflow[0].get(
        "/api/v1/workspace/results/download",
        params={"kind": "report_zip", "key": json.dumps(meta["dataset_token"])},
        headers=workflow[1],
    )
    assert report_zip.status_code == 200
    with ZipFile(BytesIO(report_zip.content)) as archive:
        manifest = json.loads(archive.read("metadata.json"))
        assert "set_comparison" in manifest.get("omitted_figures", {})


def test_prm_target_label_follows_candidate_review(workflow, monkeypatch):
    from io import BytesIO
    from zipfile import ZipFile

    setup_lipids(workflow, monkeypatch)
    version = run_lipids(workflow)
    post = workflow[-1]
    rows = query(workflow, version)["candidates"]["rows"]
    for name in ("Synthetic A", "Synthetic B"):
        row = next(row for row in rows if row["feature_id"] == "f0" and row["name"] == name)
        post(
            "/lipids/review",
            {
                "version": version,
                "feature_id": "f0",
                "candidate_ids": [row["candidate_id"]],
            },
        ).raise_for_status()
        result = post(
            "/lipids/prm",
            {
                "version": version,
                "targets": [{"feature_id": "f0", "charge": 1}],
                "settings": {
                    "model": "exploris_480",
                    "polarity": "Positive",
                    "resolution": 30000,
                    "max_it": 50,
                    "isolation": 1,
                    "hcd": [25],
                    "runtime": 5,
                },
            },
        )
        result.raise_for_status()
        with ZipFile(BytesIO(result.content)) as archive:
            import csv

            target = next(csv.DictReader(StringIO(archive.read("targets.csv").decode())))
        assert target["Compound"] == f"f0 - {name}"


def test_profile_and_acquisition_msms_are_bound_to_original_scan_and_saved(workflow, monkeypatch):
    from base64 import b64encode

    masses = write_annotation_acquisition(workflow[3] / "profile.mzML")
    database = workflow[4] / "profile-db"
    database.mkdir()
    (database / "test.sdf").write_text(
        sdf_record("LMGP01010001", "C42H80NO8P", "PC 34:2")
        + sdf_record("LMGP01010002", "C42H82NO8P", "PC 34:1")
    )
    monkeypatch.setenv("SCMM_LIPID_DATABASE_DIR", str(database))
    post = workflow[-1]
    csv = f"feature_id,mz\nparent,{masses[0]}\ncompeting,{masses[1]}\n"
    post(
        "/exchange/annotation/import",
        {
            "format": "feature_csv",
            "filename": "peaks.csv",
            "file_base64": b64encode(csv.encode()).decode(),
        },
    ).raise_for_status()
    post("/samples", {"root": "Raw", "paths": ["profile.mzML"]}).raise_for_status()
    sample = workflow[-2]()["project"]["manifest"]["samples"][0]["id"]
    version = run_lipids(workflow, resolution=None)
    candidate_ids = [row["candidate_id"] for row in query(workflow, version)["candidates"]["rows"]]
    body = {
        "source": "current",
        "version": version,
        "sample_id": sample,
        "candidate_ids": candidate_ids,
        "scan_index": 0,
    }
    revision = workflow[-2]()["revision"]
    wrong_scan = post("/lipids/spectrum/profile-review", {**body, "scan_index": 1})
    assert wrong_scan.status_code == 400 and "MS1" in wrong_scan.text, wrong_scan.text
    assert workflow[-2]()["revision"] == revision
    response = post("/lipids/spectrum/profile-review", body)
    assert response.status_code == 200, response.text
    profile = response.json()["value"]
    assert profile["status"] == "compared"
    assert profile["native_id"] == "scan=47"
    assert profile["competing_height"] == pytest.approx(350, abs=0.2)
    assert profile["fwhm_source"] == "same_scan_parent"
    key = profile["id"]

    library = (
        f"BEGIN IONS\nTITLE=reference\nPEPMASS={masses[0]}\n120 20\n140 60\n160 10\nEND IONS\n"
    )
    comparison = post(
        "/analysis/msms",
        {
            "source": "current",
            "acquisition_sample": sample,
            "scan_start": 1,
            "scan_end": 1,
            "library": library,
            "sample_pool": "Synthetic pool",
            "polarity": "positive",
        },
    )
    assert comparison.status_code == 200, comparison.text
    search = comparison.json()["value"]["layout"]["meta"]
    row = get(
        workflow, f"/analysis/annotation-evidence/record?key={search['annotation_record']}"
    ).json()["rows"][0]
    assert row["measured_scan"] == "scan=48"
    assert row["acquisition_scan_index"] == 1
    assert row["acquisition_isolation_offsets_da"] == [0.4, 0.6]
    assert row["acquisition_collision_energy"] == 25
    assert row["passes_threshold"]
    assert search["acquisition"]["sample_id"] == sample

    post("/project/save").raise_for_status()
    post("/project/open", {"path": workflow[-2]()["project"]["path"]}).raise_for_status()
    record = get(workflow, f"/analysis/annotation-evidence/record?key={key}").json()
    assert record["kind"] == "ms1_overlap"
    assert record["profile_review"]["profile"] == profile["profile"]
    assert query(workflow, version)["candidates"]["total"] == 2


def test_mzxml_ms2_preserves_unknown_acquisition_metadata(tmp_path):
    import pyopenms as oms

    from scMM.analysis.external_annotations import acquisition_msms

    mzml = tmp_path / "input.mzML"
    mzxml = tmp_path / "input.mzXML"
    write_annotation_acquisition(mzml)
    experiment = oms.MSExperiment()
    oms.MzMLFile().load(str(mzml), experiment)
    oms.MzXMLFile().store(str(mzxml), experiment)
    with pytest.raises(ValueError, match="缺少谱型"):
        acquisition_msms(mzxml, start=1)
    spectra, details = acquisition_msms(mzxml, start=1, unknown_spectrum_type="centroid")
    assert details["first_scan"] == details["last_scan"] == 1
    assert spectra[0]["metadata"]["spectrum_type_source"] == "user"
    assert spectra[0]["metadata"]["acquisition_collision_energy"] is None


def test_msms_failed_fragments_can_be_linked_and_reopened(workflow, monkeypatch):
    from base64 import b64encode

    data = setup_lipids(workflow, monkeypatch)
    post = workflow[-1]
    version = run_lipids(workflow)
    chosen = query(workflow, version, feature_id="f0")["suggested"][0]
    spectrum = f"BEGIN IONS\nTITLE=scan\nPEPMASS={data.var.mz.iloc[0]}\n100 4\n120 1\nEND IONS\n"
    response = post(
        "/analysis/msms",
        {
            "source": "current",
            "measured": spectrum,
            "library": spectrum,
            "sample_pool": "pooled fixture",
            "polarity": "positive",
        },
    )
    assert response.status_code == 200, response.text
    record_id = response.json()["value"]["layout"]["meta"]["annotation_record"]
    original = get(workflow, f"/analysis/annotation-evidence/record?key={record_id}").json()
    assert original["rows"][0]["matched_fragments"] == 2
    assert original["rows"][0]["passes_threshold"] is False
    target = {
        "source": "current",
        "kind": "candidate",
        "id": chosen,
        "version": version,
        "feature_id": "f0",
    }
    body = {"record_id": record_id, "row": 0, "target": target, "reason": "reference available"}
    wrong = {**body, "target": {**target, "feature_id": "f1"}}
    before = workflow[-2]()["revision"]
    assert post("/analysis/annotation-evidence/apply", wrong).status_code == 400
    preview = post("/analysis/annotation-evidence/preview", body)
    assert preview.status_code == 200, preview.text
    assert preview.json()["value"]["scope"]["sample_pool"] == "pooled fixture"
    assert workflow[-2]()["revision"] == before
    applied = post("/analysis/annotation-evidence/apply", body)
    assert applied.status_code == 200, applied.text
    assert applied.json()["value"]["target"]["database"]["database_record_id"]
    withdrawn = post("/analysis/annotation-evidence/apply", {**body, "decision": "withdrawn"})
    assert withdrawn.json()["value"]["decision"] == "withdrawn"
    assert len(withdrawn.json()["value"]["history"]) == 2
    post("/project/save").raise_for_status()
    post("/project/open", {"path": workflow[-2]()["project"]["path"]}).raise_for_status()
    records = get(workflow, "/analysis/annotation-evidence?source=current&feature=f0").json()
    assert records["searches"][0]["current"] is True
    assert records["links"][0]["decision"] == "withdrawn"
    assert get(workflow, f"/analysis/annotation-evidence/record?key={record_id}").json() == original
    bundle = get(workflow, f"/exchange/annotation/export?revision={workflow[-2]()['revision']}")
    assert bundle.status_code == 200, bundle.text
    post("/project", {"name": "evidence-exchange"}).raise_for_status()
    imported = post(
        "/exchange/annotation/import",
        {
            "format": "package",
            "filename": "evidence.zip",
            "file_base64": b64encode(bundle.content).decode(),
        },
    )
    assert imported.status_code == 200, imported.text
    assert get(workflow, f"/analysis/annotation-evidence/record?key={record_id}").json() == original


def test_lipid_http_roundtrip_preserves_matrix_snr_analysis_and_all_candidates(
    workflow, monkeypatch
):
    original = setup_lipids(workflow, monkeypatch)
    workflow[-1](
        "/analysis/operation",
        {"operation": "reduce", "options": {"method": "pca", "store_key": "X_pca"}},
    ).raise_for_status()
    token = get(workflow, "/analysis").json()["token"]
    version = run_lipids(workflow)
    result = query(workflow, version)
    assert result["candidates"]["total"] == 4
    assert result["isotopes"]["total"] == 8
    relation = result["isotopes"]["rows"][0]
    spectrum = workflow[-1](
        "/lipids/isotope-spectrum", {"version": version, "relation_id": relation["relation_id"]}
    )
    assert spectrum.status_code == 200, spectrum.text
    figure = spectrum.json()["value"]
    assert "theoretical_peak" in figure["layout"]["meta"]["export_tables"]
    assert any("Theoretical" in trace.get("name", "") for trace in figure["data"])
    assert result["total_features"] == 4
    assert {r["name"] for r in result["candidates"]["rows"]} == {"Synthetic A", "Synthetic B"}
    assert get(workflow, "/analysis").json()["token"] == token
    assert "X_pca" in get(workflow, "/analysis").json()["embeddings"]
    response = workflow[-1](
        "/lipids/export", {"version": version, "kind": "matrix", "filters": {"isotopes": "hide"}}
    )
    frame = pd.read_csv(StringIO(response.text), index_col=0, float_precision="round_trip")
    assert list(frame.columns) == ["Label", "f0", "f2", "f3"]
    np.testing.assert_array_equal(frame.drop(columns="Label").to_numpy(), original.X[:, [0, 2, 3]])
    current = pd.read_csv(
        StringIO(get(workflow, "/results/download?kind=matrix").text),
        index_col=0,
        float_precision="round_trip",
    )
    np.testing.assert_array_equal(current.drop(columns="Label").to_numpy(), original.X)
    workflow[-1]("/project/save").raise_for_status()
    path = workflow[-2]()["project"]["path"]
    workflow[-1]("/project/open", {"path": path}).raise_for_status()
    assert query(workflow, version)["candidates"]["total"] == 4
    manager, headers = workflow[2], workflow[1]
    with manager.access(headers["X-SCMM-Workspace"]) as workspace:
        data = workspace.project.workspace.require_data()
        np.testing.assert_array_equal(data.layers["feature_snr"], original.layers["feature_snr"])
        assert STORAGE_KEY in data.uns
        assert STORAGE_KEY not in workspace.project.workspace._original.uns
        assert data.var["lipid_isotope_match"].tolist() == [False, True, False, False]


def test_rules_review_versions_and_failed_mutations_are_atomic(workflow, monkeypatch):
    setup_lipids(workflow, monkeypatch)
    version = run_lipids(workflow)
    result = query(workflow, version, feature_id="f0", limit=1)
    assert result["candidates"]["total"] == 2 and len(result["suggested"]) == 2
    selected = result["suggested"][:1]
    workflow[-1](
        "/lipids/review", {"version": version, "feature_id": "f0", "candidate_ids": selected}
    ).raise_for_status()
    assert (
        query(workflow, version, feature_id="f0", filters={"candidates": "top"})["candidates"][
            "total"
        ]
        == 1
    )
    workflow[-1](
        "/lipids/review", {"version": version, "feature_id": "f0", "candidate_ids": None}
    ).raise_for_status()
    assert (
        query(workflow, version, feature_id="f0", filters={"candidates": "top"})["candidates"][
            "total"
        ]
        == 2
    )
    before = workflow[-2]()
    invalid = workflow[-1](
        "/lipids/review",
        {"version": version, "feature_id": "f0", "candidate_ids": ["not-a-candidate"]},
    )
    assert invalid.status_code == 400 and workflow[-2]() == before
    relation = query(workflow, version)["isotopes"]["rows"][0]
    workflow[-1](
        "/lipids/review",
        {"version": version, "relation_id": relation["relation_id"], "review": "rejected"},
    ).raise_for_status()
    assert query(workflow, version)["isotopes"]["rows"][0]["review"] == "rejected"
    second = run_lipids(workflow)
    assert len(get(workflow, "/lipids").json()["versions"]) == 2
    workflow[-1]("/lipids/activate", {"version": ""}).raise_for_status()
    assert get(workflow, "/lipids").json()["active"] == ""
    workflow[-1]("/lipids/activate", {"version": version}).raise_for_status()
    assert get(workflow, "/lipids").json()["active"] == version
    assert second != version


def test_rule_import_presets_and_reordering_need_no_recalculation(workflow, monkeypatch):
    setup_lipids(workflow, monkeypatch)
    version = run_lipids(workflow)
    text = "kind,level,value,polarity,adduct,score\nclass,CATEGORY,GP,pos,,7\n"
    response = workflow[-1]("/lipids/rules/import", {"format": "csv", "content": text})
    assert response.status_code == 200, response.text
    rules = response.json()
    workflow[-1]("/lipids/presets", {"name": "自定义", "rules": rules}).raise_for_status()
    assert "自定义" in get(workflow, "/lipids").json()["presets"]
    assert workflow[-1]("/lipids/presets", {"name": "自定义", "rules": rules}).status_code == 400
    monkeypatch.setattr(
        "scMM.application.web_lipids.load_database", lambda *args: pytest.fail("unneeded search")
    )
    workflow[-1]("/lipids/rules/apply", {"version": version, "rules": rules}).raise_for_status()
    assert all(r["rule_score"] == 7 for r in query(workflow, version)["candidates"]["rows"])
    response = workflow[-1]("/lipids/export", {"version": version, "kind": "rules"})
    assert response.json()["rules"][0]["score"] == 7


def test_invalid_inputs_stale_revision_and_stale_exports(workflow, monkeypatch):
    setup_lipids(workflow, monkeypatch)
    before = workflow[-2]()
    assert (
        workflow[-1](
            "/lipids/run", {"options": {**options(), "isotope_tolerance": -0.1}}
        ).status_code
        == 422
    )
    assert workflow[-2]() == before
    assert (
        workflow[-1]("/lipids/run", {"options": {**options(), "adducts": ["[M-H]-"]}}).status_code
        == 400
    )
    assert workflow[-2]() == before
    version = run_lipids(workflow)
    old_revision = workflow[-2]()["revision"]
    workflow[-1]("/lipids/activate", {"version": version}).raise_for_status()
    response = workflow[0].post(
        "/api/v1/workspace/lipids/review",
        headers=workflow[1],
        json={
            "revision": old_revision,
            "version": version,
            "feature_id": "f0",
            "candidate_ids": [],
        },
    )
    assert response.status_code == 409
    workflow[-1](
        "/analysis/operation", {"operation": "normalize", "options": {"method": "total"}}
    ).raise_for_status()
    assert query(workflow, version)["candidates"]["total"] == 4
    workflow[-1](
        "/analysis/operation", {"operation": "restore", "options": {"layer": "scmm_input_0"}}
    ).raise_for_status()
    workflow[-1](
        "/analysis/operation", {"operation": "filter", "options": {"min_total": 1000.0}}
    ).raise_for_status()
    assert not get(workflow, "/lipids").json()["versions"][0]["valid"]
    assert workflow[-1]("/lipids/export", {"version": version, "kind": "matrix"}).status_code == 400
    assert workflow[-1]("/lipids/activate", {"version": version}).status_code == 400


def test_empty_annotation_keeps_matrix_and_exports_headers(workflow, monkeypatch):
    original = setup_lipids(workflow, monkeypatch)
    version = run_lipids(workflow, adducts=["[M+Cl]-"], polarity="neg")
    result = query(workflow, version)
    assert result["candidates"]["total"] == 0 and len(result["features"]) == 4
    response = workflow[-1]("/lipids/export", {"version": version, "kind": "candidates"})
    assert "feature_id" in response.text.splitlines()[0]
    response = workflow[-1](
        "/lipids/export",
        {"version": version, "kind": "matrix", "filters": {"include_unannotated": False}},
    )
    assert pd.read_csv(StringIO(response.text), index_col=0).shape == (40, 1)
    with workflow[2].access(workflow[1]["X-SCMM-Workspace"]) as workspace:
        np.testing.assert_array_equal(workspace.project.workspace.data.X, original.X)


def test_save_reload_manual_state_and_filtered_csv_full_precision(workflow, monkeypatch):
    original = setup_lipids(workflow, monkeypatch)
    version = run_lipids(workflow)
    result = query(workflow, version, feature_id="f0")
    candidate = result["candidates"]["rows"][0]
    workflow[-1](
        "/lipids/review",
        {"version": version, "feature_id": "f0", "candidate_ids": [candidate["candidate_id"]]},
    ).raise_for_status()
    relation = result["isotopes"]["rows"][0]
    workflow[-1](
        "/lipids/review",
        {"version": version, "relation_id": relation["relation_id"], "review": "accepted"},
    ).raise_for_status()
    workflow[-1]("/project/save").raise_for_status()
    path = workflow[-2]()["project"]["path"]
    workflow[-1]("/project/open", {"path": path}).raise_for_status()
    result = query(workflow, version, feature_id="f0")
    assert result["selected"]["f0"] == [candidate["candidate_id"]]
    assert any(r["review"] == "accepted" for r in result["isotopes"]["rows"])
    response = workflow[-1](
        "/lipids/export",
        {
            "version": version,
            "kind": "matrix",
            "filters": {"adduct_mode": "strongest", "candidates": "all"},
        },
    )
    frame = pd.read_csv(StringIO(response.text), index_col=0, float_precision="round_trip")
    np.testing.assert_allclose(
        frame.drop(columns="Label").to_numpy(), original.X[:, :3], rtol=2e-16
    )
    assert (
        workflow[-1](
            "/lipids/export",
            {"version": version, "kind": "matrix", "filters": {"adduct_mode": "specified"}},
        ).status_code
        == 400
    )
    workflow[-1]("/analysis/operation", {"operation": "reset", "options": {}}).raise_for_status()
    with workflow[2].access(workflow[1]["X-SCMM-Workspace"]) as workspace:
        assert not annotation_store(workspace.project.workspace.data)["versions"]


def test_builtin_presets_available_without_preferences_and_custom_values_preserved(
    tmp_path, monkeypatch
):
    import json

    from scMM.application.web_lipids import rules_presets, save_rules_preset

    monkeypatch.setenv("SCMM_PREFERENCES", str(tmp_path / "preferences.json"))
    presets = rules_presets()
    assert len(presets) == 5
    assert all(p["rules"] and p["name"] == name for name, p in presets.items())
    assert not (tmp_path / "lipid-rules.json").exists()
    name = next(iter(presets))
    override = {**presets[name], "rules": []}
    (tmp_path / "lipid-rules.json").write_text(json.dumps({name: override}))
    assert rules_presets()[name]["rules"] == []
    result = save_rules_preset("custom", {"schema_version": 1, "rules": []})
    assert len(result) == 6
    assert set(json.loads((tmp_path / "lipid-rules.json").read_text(encoding="utf-8"))) == {
        name,
        "custom",
    }
    with pytest.raises(ValueError, match="已存在"):
        save_rules_preset(name, override)


def test_network_charts_save_manual_mapping_exports_and_failed_update(workflow, monkeypatch):
    setup_lipids(workflow, monkeypatch)
    version = run_lipids(workflow, network={"min_joint_cells": 10})
    body = {"version": version, "view": {"node_limit": 1}}
    response = workflow[-1]("/lipids/charts", body)
    assert response.status_code == 200, response.text
    chart = response.json()
    assert chart["pie"]["denominator"] == 4
    assert sum(r["count"] for r in chart["pie"]["counts"]) == 4
    assert chart["network"]["truncated"] and len(chart["network"]["nodes"]) == 1
    assert not chart["network"]["molecule_nodes"]  # Two isomer candidates per feature.
    before = workflow[-2]()
    invalid = workflow[-1](
        "/lipids/representative", {"version": version, "database_id": "invalid", "feature_id": "f0"}
    )
    assert invalid.status_code == 400 and before == workflow[-2]()
    invalid = workflow[-1](
        "/lipids/charts/save", {"version": version, "view": {"scope": "condition:guessed"}}
    )
    assert invalid.status_code == 400 and before == workflow[-2]()
    invalid = workflow[-1](
        "/lipids/run", {"options": {**options(), "network": {"condition_field": "not-a-field"}}}
    )
    assert invalid.status_code == 400 and before == workflow[-2]()
    assert (
        workflow[-1](
            "/lipids/run", {"options": {**options(), "network": {"support_all": 1.1}}}
        ).status_code
        == 422
    )
    rows = query(workflow, version)["candidates"]["rows"]
    selected = next(r for r in rows if r["feature_id"] == "f0")
    workflow[-1](
        "/lipids/review",
        {"version": version, "feature_id": "f0", "candidate_ids": [selected["candidate_id"]]},
    ).raise_for_status()
    chart = workflow[-1](
        "/lipids/charts", {"version": version, "view": {"graph": "molecule"}}
    ).json()
    assert len(chart["network"]["molecule_nodes"]) == 1
    identity = chart["network"]["nodes"][0]["id"]
    workflow[-1](
        "/lipids/representative", {"version": version, "database_id": identity, "feature_id": "f0"}
    ).raise_for_status()
    workflow[-1](
        "/lipids/charts/save",
        {
            "version": version,
            "view": {"graph": "molecule", "node_limit": 2},
            "filters": {"isotopes": "hide"},
        },
    ).raise_for_status()
    workflow[-1]("/project/save").raise_for_status()
    path = workflow[-2]()["project"]["path"]
    workflow[-1]("/project/open", {"path": path}).raise_for_status()
    assert query(workflow, version)["chart_view"]["graph"] == "molecule"
    assert query(workflow, version)["chart_filters"]["isotopes"] == "hide"
    chart = workflow[-1]("/lipids/charts", {"version": version}).json()
    assert (
        chart["network"]["kind"] == "feature"
    )  # Explicit request defaults override saved settings.
    for kind in [
        "pie",
        "feature_nodes",
        "feature_edges",
        "molecule_nodes",
        "molecule_edges",
        "network_evidence",
        "charts",
    ]:
        response = workflow[-1](
            "/lipids/export", {"version": version, "kind": kind, "view": {"node_limit": 1}}
        )
        assert response.status_code == 200, response.text
        if kind == "feature_nodes":
            frame = pd.read_csv(StringIO(response.text))
            assert len(frame) == 4  # Node cap is never a table-export cap.
            assert set(frame.layer) == {"scmm_input_0"}
        if kind == "charts":
            assert response.json()["network"]["method"] == "spearman"
            assert response.json()["evidence"]


def test_network_condition_changes_stale_download_and_preserve_other_fields(workflow, monkeypatch):
    setup_lipids(workflow, monkeypatch)
    manager, headers = workflow[2], workflow[1]
    with manager.access(headers["X-SCMM-Workspace"]) as workspace:
        workspace.project.workspace.data.obs["condition"] = "control"
    version = run_lipids(workflow, network={"condition_field": "condition", "min_joint_cells": 10})
    response = workflow[-1](
        "/lipids/charts", {"version": version, "view": {"scope": "condition:control"}}
    )
    assert response.status_code == 200
    assert response.json()["network"]["edges"]
    with manager.access(headers["X-SCMM-Workspace"]) as workspace:
        workspace.project.workspace.data.obs["unrelated"] = "new"
    assert get(workflow, "/lipids").json()["versions"][0]["valid"]
    with manager.access(headers["X-SCMM-Workspace"]) as workspace:
        data = workspace.project.workspace.data
        data.obs.loc[data.obs["sample"] == "a", "condition"] = "treated"
    assert not get(workflow, "/lipids").json()["versions"][0]["valid"]
    for kind in ["charts", "feature_edges", "molecule_nodes", "network_evidence"]:
        assert workflow[-1]("/lipids/export", {"version": version, "kind": kind}).status_code == 400


def test_display_sorting_is_global_and_does_not_change_recommendations(workflow, monkeypatch):
    setup_lipids(workflow, monkeypatch)
    version = run_lipids(workflow)
    original = query(workflow, version)
    sorting = {
        "candidate_sort": "name",
        "candidate_descending": True,
        "relation_sort": "valid_cells",
        "relation_descending": True,
    }
    ordered = query(workflow, version, sorting=sorting)
    names = [r["name"] for r in ordered["candidates"]["rows"]]
    assert names == sorted(names, reverse=True)
    expected = sorted(original["isotopes"]["rows"], key=lambda r: r["valid_cells"], reverse=True)
    pages = [
        query(workflow, version, sorting=sorting, relation_offset=i, limit=1)["isotopes"]["rows"][0]
        for i in range(len(expected))
    ]
    assert [r["relation_id"] for r in pages] == [r["relation_id"] for r in expected]
    assert query(workflow, version)["suggested"] == original["suggested"]
    assert ordered["selected"] == original["selected"]
    exported = workflow[-1](
        "/lipids/export", {"version": version, "kind": "candidates", "sorting": sorting}
    )
    exported.raise_for_status()
    assert pd.read_csv(StringIO(exported.text))["name"].tolist() == names
    assert (
        workflow[-1](
            "/lipids/query", {"version": version, "sorting": {"candidate_sort": "unknown"}}
        ).status_code
        == 422
    )
    features = get(workflow, "/analysis/features?query=Synthetic+B&sort=mz").json()
    assert features["total"] > 0
    assert all("PC(10:0)" in r["label"] for r in features["rows"])


@pytest.mark.parametrize("catalog", [False, True])
def test_spectrum_review_sync_audit_export_identity_and_roundtrip(workflow, monkeypatch, catalog):
    from scMM.util.lipid_isotopes import adduct_shift

    original = setup_lipids(workflow, monkeypatch)
    original.var.loc["f2", "mz"] = original.var.loc["f0", "mz"] + (
        adduct_shift("[M+Na]+") - adduct_shift("[M+H]+")
    )
    original.write_h5ad(workflow[4] / "spectrum.h5ad")
    post = workflow[-1]
    post("/dataset/import", {"root": "Output", "path": "spectrum.h5ad"}).raise_for_status()
    if catalog:
        post("/ions/initialize", {"linearity": "linear_abundance"}).raise_for_status()
    version = run_lipids(workflow, adducts=["[M+H]+", "[M+Na]+"])
    result = query(workflow, version)
    chosen = next(
        r
        for r in result["candidates"]["rows"]
        if r["feature_id"] == "f0" and r["name"] == "Synthetic A"
    )
    isotope = next(
        r for r in result["isotopes"]["rows"] if r["parent_candidate_id"] == chosen["candidate_id"]
    )
    adduct = next(
        r
        for r in result["adduct_relations"]
        if chosen["candidate_id"] in r["candidate_ids"]
        and {r["source"], r["target"]} == {"f0", "f2"}
    )
    initial = post("/lipids/spectrum", {"version": version, "feature_id": "f0"}).json()["value"]
    assert initial["spectrum_kind"] == "feature_sticks" and not initial["intensity_missing"]
    np.testing.assert_array_equal(
        [p["intensity"] for p in initial["peaks"]], original.X.mean(axis=0)
    )
    assert {r["type"] for r in initial["relations"]} == {"adduct", "isotope"}
    metadata = {
        "lipid_version": version,
        "lipid_review_revision": initial["review_revision"],
        "dataset_token": initial["dataset_token"],
    }

    def check(value=metadata):
        return workflow[0].post(
            "/api/v1/workspace/figures/check", headers=workflow[1], json={"metadata": value}
        )

    assert check().status_code == 204
    isotope_figure = post(
        "/lipids/isotope-spectrum", {"version": version, "relation_id": isotope["relation_id"]}
    ).json()["value"]
    isotope_metadata = isotope_figure["layout"]["meta"]
    assert isotope_metadata["lipid_version"] == version
    assert isotope_metadata["lipid_review_revision"] == initial["review_revision"]
    assert isotope_metadata["dataset_token"] == initial["dataset_token"]
    assert check(isotope_metadata).status_code == 204
    for relation_id in (isotope["relation_id"], adduct["relation_id"]):
        post(
            "/lipids/review", {"version": version, "relation_id": relation_id, "review": "accepted"}
        ).raise_for_status()
    post(
        "/lipids/review",
        {
            "version": version,
            "feature_id": "f0",
            "candidate_ids": [chosen["candidate_id"]],
            "annotation_name": "人工名称",
        },
    ).raise_for_status()
    updated = query(workflow, version)
    assert updated["annotation_names"] == {"f0": "人工名称", "f1": "人工名称", "f2": "人工名称"}
    assert updated["linked_annotations"]["f1"]["candidate_ids"] == [chosen["candidate_id"]]
    assert len(updated["selected"]["f2"]) == 1
    assert updated["audit"][-1]["affected_features"] == ["f0", "f1", "f2"]
    assert check().status_code == 400
    assert check(isotope_metadata).status_code == 400
    spectrum = post("/lipids/spectrum", {"version": version, "feature_id": "f0"}).json()["value"]
    metadata["lipid_review_revision"] = spectrum["review_revision"]
    assert check().status_code == 204
    assert "M+1" in next(p["label"] for p in spectrum["peaks"] if p["feature_id"] == "f1")
    assert next(p["role"] for p in spectrum["peaks"] if p["feature_id"] == "f2") == "adduct"
    before = workflow[-2]()
    invalid = post(
        "/lipids/review",
        {
            "version": version,
            "feature_id": "f0",
            "candidate_ids": ["invalid"],
            "relation_id": isotope["relation_id"],
            "review": "rejected",
        },
    )
    assert invalid.status_code == 400 and workflow[-2]() == before
    assert query(workflow, version)["audit"] == updated["audit"]
    exported = post("/lipids/export", {"version": version, "kind": "candidates"})
    exported.raise_for_status()
    table = pd.read_csv(StringIO(exported.text))
    assert set(table.ms2_status) == {"not_supplied"}
    assert {"database_sha256", "database_source", "database_filename", "annotation_name"} <= set(
        table
    )
    exported_isotopes = post("/lipids/export", {"version": version, "kind": "isotopes"})
    exported_isotopes.raise_for_status()
    isotope_table = pd.read_csv(StringIO(exported_isotopes.text))
    assert {
        "database_sha256",
        "database_record_id",
        "database_filename",
        "ms2_scope_feature_id",
    } <= set(isotope_table)
    assert set(isotope_table.ms2_status) == {"not_supplied"}
    rerun = run_lipids(workflow, adducts=["[M+H]+", "[M+Na]+"])
    inherited = query(workflow, rerun)
    assert inherited["selected"] == updated["selected"]
    assert inherited["annotation_names"] == updated["annotation_names"]
    assert inherited["audit"] == updated["audit"]
    # Adding another source preserves source identities and reviewed group membership.
    (workflow[4] / "database" / "other.sdf").write_text(
        sdf_record("other-source", formula="C11H22", name="Other source")
    )
    rerun = run_lipids(workflow, adducts=["[M+H]+", "[M+Na]+"], databases=["other.sdf"])
    post(
        "/lipids/review",
        {
            "version": rerun,
            "feature_id": "f0",
            "candidate_ids": [chosen["candidate_id"]],
            "annotation_name": "多库审核名称",
        },
    ).raise_for_status()
    multiple_sources = query(workflow, rerun)
    assert multiple_sources["annotation_names"] == {
        "f0": "多库审核名称",
        "f1": "多库审核名称",
        "f2": "多库审核名称",
    }
    assert multiple_sources["selected"] == updated["selected"]
    post("/project/save").raise_for_status()
    path = workflow[-2]()["project"]["path"]
    post("/project/open", {"path": path}).raise_for_status()
    assert query(workflow, rerun)["annotation_names"] == multiple_sources["annotation_names"]
    with workflow[2].access(workflow[1]["X-SCMM-Workspace"]) as workspace:
        np.testing.assert_array_equal(workspace.project.workspace.data.X, original.X)
        if catalog:
            root = next(iter(workspace.project.ion_state["roots"].values()))
            assert STORAGE_KEY not in root["data"].uns


def test_feature_only_mass_candidates_and_spectrum_do_not_fabricate_intensity(
    workflow, monkeypatch
):
    import base64

    data = setup_lipids(workflow, monkeypatch)
    post = workflow[-1]
    imported = post(
        "/exchange/annotation/import",
        {
            "format": "feature_csv",
            "filename": "features.csv",
            "file_base64": base64.b64encode(
                data.var.to_csv(index_label="feature_id").encode()
            ).decode(),
        },
    )
    assert imported.status_code == 200, imported.text
    version = run_lipids(workflow, resolution=None)
    result = query(workflow, version)
    assert result["candidates"]["total"] == 4 and result["isotopes"]["total"] == 0
    assert result["network_parameters"] is None
    spectrum = post("/lipids/spectrum", {"version": version, "feature_id": "f0"})
    spectrum.raise_for_status()
    value = spectrum.json()["value"]
    assert value["intensity_missing"] and all(p["intensity"] is None for p in value["peaks"])
    assert value["intensity_source"]["quantitation_available"] is False
    assert post("/lipids/export", {"version": version, "kind": "matrix"}).status_code == 400
    post("/project/save").raise_for_status()
    path = workflow[-2]()["project"]["path"]
    post("/project/open", {"path": path}).raise_for_status()
    assert query(workflow, version)["candidates"]["total"] == 4


def test_database_presets_do_not_share_nested_metadata():
    from scMM.application.lipid_database import database_presets

    preset = database_presets()[0]
    expected = dict(preset["curation"])
    preset["curation"]["changed"] = ["edited"]
    assert database_presets()[0]["curation"] == expected


def test_preset_and_additional_only_database_never_download_lmsd(workflow, monkeypatch):
    setup_lipids(workflow, monkeypatch)
    monkeypatch.setattr(
        "scMM.application.web_lipids.prepare_database", lambda: pytest.fail("unnecessary download")
    )
    for selected in (
        {"database": "preset:mammalian_cells"},
        {"database": "", "databases": ["preset:mammalian_cells"]},
    ):
        version = run_lipids(workflow, **selected)
        assert query(workflow, version)["database"]["filename"] == "preset:mammalian_cells"
    choices = get(workflow, "/lipids").json()["database"]["presets"]
    assert any(
        item["id"] == "preset:mammalian_cells" and item["ms2_status"] == "not_supplied"
        for item in choices
    )


@pytest.mark.parametrize("format", ["matrix_csv", "h5ad"])
@pytest.mark.parametrize("signed", [False, True])
def test_independent_matrix_mass_only_annotation_preserves_value_provenance(
    workflow, monkeypatch, format, signed
):
    import base64

    from anndata import AnnData

    original = setup_lipids(workflow, monkeypatch)
    values = original.X - 800.0 if signed else original.X
    data = AnnData(values, obs=original.obs.copy(), var=original.var.copy())
    post = workflow[-1]
    payload = {
        "format": format,
        "filename": "external." + ("csv" if format == "matrix_csv" else "h5ad"),
    }
    if format == "matrix_csv":
        payload.update(
            matrix_csv=pd.DataFrame(values, index=data.obs_names, columns=data.var_names).to_csv(
                index_label="observation_id"
            ),
            features_csv=data.var.to_csv(index_label="feature_id"),
        )
    else:
        path = workflow[4] / "unknown-origin.h5ad"
        data.write_h5ad(path)
        payload["file_base64"] = base64.b64encode(path.read_bytes()).decode()
    imported = post("/exchange/annotation/import", payload)
    assert imported.status_code == 200, imported.text
    assert get(workflow, "/lipids").json()["layers"] == []
    assert post("/lipids/run", {"options": options()}).status_code == 400
    version = run_lipids(workflow, mass_only=True, resolution=None)
    result = query(workflow, version)
    assert result["parameters"]["mass_only"] is True
    assert result["candidates"]["total"] == 4
    assert result["isotopes"]["total"] == 0 and result["network_parameters"] is None
    response = post("/lipids/spectrum", {"version": version, "feature_id": "f0"})
    assert response.status_code == 200, response.text
    spectrum = response.json()["value"]
    assert spectrum["mass_only"] and not spectrum["intensity_missing"]
    assert spectrum["intensity_source"]["value_state"] == "unknown"
    assert spectrum["intensity_source"]["kind"] == "matrix_values"
    assert spectrum["relative_intensity_allowed"] is False
    assert spectrum["intensity_label"] == "Mean matrix value"
    np.testing.assert_allclose(
        [peak["intensity"] for peak in spectrum["peaks"]],
        values.mean(axis=0),
        rtol=8 * np.finfo(float).eps,
        atol=0,
    )
    assert (
        next(v for v in get(workflow, "/lipids").json()["versions"] if v["id"] == version)[
            "mass_only"
        ]
        is True
    )
    post("/project/save").raise_for_status()
    saved = workflow[-2]()["project"]["path"]
    post("/project/open", {"path": saved}).raise_for_status()
    assert query(workflow, version)["candidates"]["total"] == 4


def test_folded_isotope_review_updates_all_members_in_one_revision(workflow, monkeypatch):
    setup_lipids(workflow, monkeypatch)
    version = run_lipids(workflow)
    groups = query(workflow, version)["isotope_groups"]["rows"]
    group = next(group for group in groups if len(group) > 1)
    ids = [row["relation_id"] for row in group]
    current = workflow[-2]()
    post = workflow[-1]
    body = {"version": version, "relation_ids": [*ids, "wrong-id"], "review": "rejected"}
    assert post("/lipids/review", body).status_code == 400
    assert workflow[-2]() == current
    body["relation_ids"] = ids
    post("/lipids/review", body).raise_for_status()
    assert workflow[-2]()["revision"] == current["revision"] + 1
    found = query(workflow, version)["isotopes"]["rows"]
    assert [row["review"] for row in found if row["relation_id"] in ids] == ["rejected"] * len(ids)
    local = post("/lipids/isotope-spectrum", {"version": version, "relation_id": ids[-1]})
    assert local.json()["value"]["layout"]["meta"]["relation"]["review"] == "rejected"


def test_database_polarity_and_cross_polarity_review_isolation(workflow, monkeypatch):
    setup_lipids(workflow, monkeypatch)
    version = run_lipids(workflow)
    post = workflow[-1]
    post(
        "/lipids/review",
        {
            "version": version,
            "feature_id": "f0",
            "candidate_ids": [],
            "annotation_name": "正离子",
        },
    ).raise_for_status()
    before = workflow[-2]()
    response = post(
        "/lipids/run",
        {
            "options": {
                **options(),
                "database": "test.sdf",
                "databases": ["preset:algae"],
                "polarity": "neg",
                "adducts": ["[M-H]-"],
            }
        },
    )
    assert response.status_code == 400 and "不支持当前离子模式" in response.text
    assert workflow[-2]() == before
    negative = run_lipids(workflow, polarity="neg", adducts=["[M-H]-"])
    result = query(workflow, negative)
    assert not result["annotation_names"] and not result["selected"]
    assert query(workflow, version)["annotation_names"]["f0"] == "正离子"


def test_lipid_query_feature_offset_independent_from_table_offset(workflow, monkeypatch):
    setup_lipids(workflow, monkeypatch)
    version = run_lipids(workflow)
    post = workflow[-1]
    res = post(
        "/lipids/query",
        {
            "version": version,
            "feature_id": "f0",
            "offset": 50,
            "feature_offset": 0,
            "limit": 50,
        },
    )
    res.raise_for_status()
    payload = res.json()
    assert payload["candidate_groups"] == []
    assert len(payload["feature_candidate_groups"]) >= 1


def test_compare_versions_by_stable_identity():
    from scMM.application.web_lipids import version_changes

    def version(ids, choice):
        return {
            "candidates": [{"feature_id": "f", "candidate_id": i} for i in ids],
            "selected": {"f": [choice]},
        }

    a, b = version("abc", "a"), version("bad", "b")
    assert version_changes(a, a) == []
    assert version_changes(a, b) == [
        dict(feature="f", added=1, removed=1, ranked=True, review=True)
    ]
