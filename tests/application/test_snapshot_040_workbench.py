"""Application-layer regressions for 0.4.0 pertpy, merge, monitor and analysis lifecycle."""

import json
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from anndata import AnnData

from scMM.application import monitor_probe, pertpy_plots, processed_merge
from scMM.application.projects import operational_parameters
from scMM.application.web_analysis import AnalysisWorkflow
from scMM.application.workbench import AnalysisWorkspace


def test_pertpy_validation_and_operational_parameters(monkeypatch):
    adata = AnnData(
        np.ones((20, 4)),
        obs=pd.DataFrame(
            {"label": np.repeat(["A", "B"], 10), "stratum": np.tile(["s1", "s2"], 10)},
            index=[f"c{i}" for i in range(20)],
        ),
        var=pd.DataFrame(index=[f"f{i}" for i in range(4)]),
    )
    with pytest.raises(ValueError, match="模式"):
        pertpy_plots.pertpy_figure(
            adata,
            condition="label",
            task="latent",
            group_names=["A", "B"],
            control="A",
            mode="CentroidSpace",
        )
    monkeypatch.setattr(
        pertpy_plots,
        "_run",
        lambda *_a, **_kw: {"coordinates": pd.DataFrame(np.zeros((20, 2)))},
    )
    latent_fig = pertpy_plots.pertpy_figure(
        adata,
        condition="label",
        task="latent",
        group_names=["A", "B"],
        control="A",
        replicate_key="stratum",
        mode="PCA",
    )
    assert latent_fig.data
    assert operational_parameters({"ppm_tol": 10.0})["eic_method"] == "assigned_centroid"


def test_monitor_probe_classifies_cluster_and_pertpy_workers(monkeypatch, tmp_path):
    root = tmp_path / "projects"
    root.mkdir()
    assert monitor_probe.worker_kind(["python", "-m", "scMM.application.cluster_diagnostics_job"])
    assert monitor_probe.worker_kind(["uv", "run", "python", "/tmp/_pertpy_worker.py", "/tmp/x"])

    class FakeProc:
        def __init__(self, pid, cmdline):
            self.pid = pid
            self.info = {"pid": pid, "cmdline": cmdline}

        def environ(self):
            return {"SCMM_PROJECT_ROOT": str(root)}

        def create_time(self):
            return 1000.0

    fake_procs = [
        FakeProc(101, ["uv", "run", "python", "/tmp/_pertpy_worker.py", "/tmp/p"]),
        FakeProc(102, ["python", "/tmp/_pertpy_worker.py", "/tmp/p"]),
        FakeProc(103, ["python", "-m", "scMM.application.cluster_diagnostics_job", "/tmp/c"]),
    ]
    monkeypatch.setattr(monitor_probe.psutil, "process_iter", lambda *_a, **_kw: fake_procs)
    scan = monitor_probe.task_scan([root])
    assert not scan["incomplete"]
    assert {task["kind"] for task in scan["tasks"]} == {"Pertpy 扰动分析", "聚类评估"}
    assert scan["pids"] == [101, 102, 103]


def test_processed_merge_rejects_mixed_eic_methods():
    def make_entry(entry_id, eic_method):
        adata = AnnData(
            np.ones((2, 2)),
            obs=pd.DataFrame({"sample_id": ["s1", "s1"]}, index=[f"{entry_id}0", f"{entry_id}1"]),
            var=pd.DataFrame(index=["100.0", "200.0"]),
        )
        adata.uns["scmm"] = {"file_meta_json": json.dumps({"eic_method": eic_method})}
        return {
            "id": entry_id,
            "data": adata,
            "baseline": adata,
            "spec": {"mass_key": None, "sample_key": "sample_id"},
        }

    options = {
        "reference": 0,
        "mode": "intersection",
        "ppm": 10.0,
        "common_observations": [],
        "mapping": [
            {"input_id": "a", "source_sample": "s1", "name": "s1_a"},
            {"input_id": "b", "source_sample": "s1", "name": "s1_b"},
        ],
    }
    with pytest.raises(ValueError, match="EIC"):
        processed_merge.prepare(
            [make_entry("a", "assigned_centroid"), make_entry("b", "profile_window")], options
        )


def test_derived_obs_distinction_and_composition_tickformat():
    adata = AnnData(
        np.array([[1.0, 2.0], [3.0, 4.0], [5.0, 6.0], [7.0, 8.0]]),
        obs=pd.DataFrame(
            {"group": ["a", "a", "b", "b"], "clusters": ["0", "0", "1", "1"]},
            index=["c0", "c1", "c2", "c3"],
        ),
        var=pd.DataFrame({"cat": ["x", "y"]}, index=["f1", "f2"]),
    )
    adata.uns["scmm_workbench"] = {
        "history_json": json.dumps(
            [
                {
                    "operation": "cluster",
                    "parameters": {"key": "clusters", "source": "X", "method": "kmeans"},
                }
            ]
        )
    }
    workspace = AnalysisWorkspace()
    workspace.replace(adata)
    project = SimpleNamespace(
        workspace=workspace,
        views={},
        saved_reports={},
        dirty=False,
    )

    class FakeAccess:
        def __init__(self):
            self.ws = SimpleNamespace(
                revision=1,
                project=project,
                require_project=lambda: project,
                check=lambda _r: None,
            )

        def __enter__(self):
            return self.ws

        def __exit__(self, *_args):
            return False

    wf = AnalysisWorkflow.__new__(AnalysisWorkflow)
    wf.store = SimpleNamespace(root="/tmp")
    wf.access = lambda *_a, **_kw: FakeAccess()
    wf.view = lambda _w: {}
    wf.require_plugin = lambda *_a: None

    # Legacy dataset (no derived_obs key) still exposes cluster_labels.
    assert wf.analysis_info("u")["cluster_labels"] == ["clusters"]

    # Composition count plot without composition_fraction must NOT format counts as %.
    res = wf.analysis_plot(
        "u",
        1,
        "set_comparison",
        {
            "group_key": "group",
            "groups": ["a", "b"],
            "composition": True,
            "annotation_key": "cat",
        },
    )
    assert res["value"]["layout"]["yaxis"]["tickformat"] != ".0%"

    # Explicitly emptied derived_obs (post-preprocess) must reject stale history binding.
    workspace.require_data().uns["scmm_workbench"]["derived_obs"] = []
    assert wf.analysis_info("u")["cluster_labels"] == []
    with pytest.raises(ValueError, match="核实"):
        wf.analysis_plot(
            "u",
            1,
            "cluster_diagnostics",
            {"cluster_key": "clusters", "view": "profile"},
        )


def test_compact_observation_options_and_sparse_summary():
    from scipy.sparse import csr_matrix

    from scMM.application.web_analysis import matrix_bytes, observation_options

    data = AnnData(
        csr_matrix(np.eye(350)),
        obs=pd.DataFrame(
            {"rt": np.arange(350), "group": ["A"] * 350, "subject": ["x", "y"] + [" "] * 348},
            index=[str(i) for i in range(350)],
        ),
    )
    options, summary, subjects = observation_options(data, True)
    assert options["rt"] == [] and summary["rt"] == dict(
        count=350, missing=0, deferred=True, min=0, max=349
    )
    assert summary["subject"]["missing"] == 348 and subjects == {"A": 2}
    assert len(observation_options(data, False)[0]["rt"]) == 350
    assert matrix_bytes(data.X) < 350 * 350
