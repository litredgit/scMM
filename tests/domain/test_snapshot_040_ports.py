"""Numeric boundaries for the 0.4.0 analysis functions adapted to the web workbench."""

import io

import numpy as np
import pandas as pd
import pytest
from anndata import AnnData

from scMM.analysis.batch_correction import correct
from scMM.analysis.cluster_trajectory import infer_branches, trajectory_figure
from scMM.analysis.embedding import reduce_dimension
from scMM.analysis.exploration import association, memberships
from scMM.analysis.mass_lists import evaluate_mass_expression, parse_mass_expression
from scMM.analysis.supervised import SupervisedAnalyzer
from scMM.analysis.supervised_diagnostics import pls_permutation
from scMM.analysis.visual_diagnostics import clustering_diagnostics, group_comparison, loadings
from scMM.application.workbench import AnalysisWorkspace
from scMM.file._alignment import target_eic
from scMM.util.intensity import write_intensity_states


def dataset():
    x = np.arange(12, dtype=float)
    labels = ["a"] * 6 + ["b"] * 6
    return AnnData(
        np.c_[x + 1, x**2 + 1, np.mod(x, 3)],
        obs=pd.DataFrame(
            {"group": labels, "x": x, "y": x**2}, index=[f"c{i}" for i in range(len(x))]
        ),
        var=pd.DataFrame({"category": ["one", "one", "two"]}, index=["f1", "f2", "f3"]),
    )


@pytest.mark.parametrize("style", ["hexbin", "contour"])
def test_density_does_not_change_association_or_source_table(style):
    data = dataset()
    options = dict(x="obs:x", y="obs:y")
    plain = association(data, **options)
    density = association(data, **options, style=style, x_margin="histogram", y_margin="kde")
    assert len(density.data) > len(plain.data)
    assert plain.layout.meta["export_tables"] == density.layout.meta["export_tables"]
    grouped = association(data, **options, group_key="group", groups=["a", "b"])
    assert [group["n"] for group in grouped.layout.meta["association_groups"]] == [6, 6]


def test_mass_lists_and_profile_trace_methods():
    tree = parse_mass_expression("(A AND B) OR (C EXCEPT B)", {"A", "B", "C"})
    groups, removed = evaluate_mass_expression(
        tree, {"A": [100.0], "B": [100.0002, 200.0], "C": [200.0, 300.0]}, 5
    )
    assert removed == 1
    assert [np.median([mass for mass, _ in group]) for group in groups] == pytest.approx(
        [100.0001, 300]
    )
    x = np.array([100.0, 100.001])
    y = np.array([1.0, 5.0])
    target = np.array([100.00075])
    assert target_eic(target, x, y, 10, "nearest_centroid") == pytest.approx([5])
    assert target_eic(target, x, y, 10, "profile_window") == pytest.approx([6])
    assert target_eic(target, x, y, 10, "profile_linear") == pytest.approx([4])
    assert target_eic(target, x, y, 5, "profile_linear") == pytest.approx([0])


def test_new_plot_tables_and_cluster_scans():
    data = dataset()
    reduce_dimension(data, n_components=2)
    figure = loadings(data, embedding="X_pca", y_component=2, label_key="category")
    assert len(pd.read_csv(io.StringIO(figure.layout.meta["export_tables"]["loadings"]))) == 3
    composition = memberships(
        data,
        group_key="group",
        groups=["a", "b"],
        composition=True,
        composition_fraction=True,
        annotation_key="category",
    )
    table = pd.read_csv(io.StringIO(composition.layout.meta["export_tables"]["composition"]))
    assert table.groupby("group_id").fraction.sum().to_list() == pytest.approx([1, 1])
    diagnostic = clustering_diagnostics(
        data,
        cluster_key="group",
        method="kmeans",
        view="scan",
        parameter="n_clusters",
        candidates=[2, 3],
    )
    assignments = pd.read_csv(io.StringIO(diagnostic.layout.meta["export_tables"]["assignments"]))
    assert set(assignments.observation_id) == set(data.obs_names)
    assert len(assignments) == 2 * data.n_obs


def test_group_plot_uses_raw_detection_and_rejects_paired_forest():
    data = dataset()
    options = dict(features=["f1", "f3"], group_key="group", groups=["a", "b"])
    with pytest.raises(ValueError, match="原始"):
        group_comparison(data, **options)
    write_intensity_states(data, {"X": "raw"})
    figure = group_comparison(data, **options)
    table = pd.read_csv(io.StringIO(figure.layout.meta["export_tables"]["comparison"]))
    assert table.loc[table.feature.eq("f3")].detected.tolist() == pytest.approx([2 / 3, 2 / 3])
    data.obs["rep"] = [f"r{k % 6}" for k in range(len(data.obs))]
    with pytest.raises(ValueError, match="同一重复"):
        group_comparison(data, **options, kind="forest", control="a", replicate_key="rep")


def test_linear_batch_correction_preserves_protected_effect_and_layer():
    batch = np.repeat(["a", "b"], 4)
    condition = np.tile(["pre", "pre", "post", "post"], 2)
    values = 50.0 + 100.0 * (batch == "b") + 5.0 * (condition == "post") + np.tile([-1.0, 1.0], 4)
    source = AnnData(
        values[:, None],
        obs=pd.DataFrame(
            {"batch": batch, "condition": condition}, index=[str(i) for i in range(8)]
        ),
    )
    with pytest.raises(ValueError, match="混杂"):
        correct(
            AnnData(source.X.copy(), obs=source.obs.assign(confounded=batch)),
            batch_key="batch",
            method="linear",
            covariates=["confounded"],
        )
    workspace = AnalysisWorkspace()
    workspace.replace(source)
    workspace.batch_correction(
        layer=None, batch_key="batch", method="linear", covariates=["condition"]
    )
    adjusted = workspace.require_data()
    np.testing.assert_allclose(adjusted.X[:4], adjusted.X[4:], atol=1e-10)
    assert adjusted.X[2:4].mean() - adjusted.X[:2].mean() == pytest.approx(5)
    np.testing.assert_array_equal(adjusted.layers["scmm_batch_correction_0"], adjusted.X)
    np.testing.assert_array_equal(source.X.ravel(), values)


def test_rooted_cluster_tree_leaves_disconnected_cluster_unassigned():
    data = dataset()
    data.obs["clusters"] = np.repeat(["a", "b", "c"], 4)
    data.obsm["layout"] = np.c_[np.repeat([5.0, 0.0, 100.0], 4), np.tile([0.0, 1.0, 2.0, 3.0], 3)]
    result = infer_branches(data, "layout", "clusters", "b", max_edge=10)
    assert result["root_index"] == 1
    assert result["cells"].loc["c8":, "pseudotime"].isna().all()
    figure = trajectory_figure(
        data,
        embedding="layout",
        cluster_key="clusters",
        root="b",
        max_edge=10,
        anchors=["c5", "c1"],
    )
    assert any(trace.name == "Manual path" for trace in figure.data)


def test_batch_correction_edge_cases_and_workspace_default_layer():
    batch = np.repeat(["a", "b"], 4)
    values = np.column_stack(
        [
            np.r_[np.full(4, 10.0), np.array([20.0, 22.0, 24.0, 26.0])],
            np.r_[np.array([1.0, 2.0, 3.0, 4.0]), np.array([11.0, 12.0, 13.0, 14.0])],
            np.r_[np.zeros(4), np.ones(4)],
        ]
    )
    cov = pd.Categorical(["x", "x", "y", "y"] * 2, categories=["x", "y", "unused"])
    source = AnnData(
        values.copy(),
        obs=pd.DataFrame({"batch": batch, "cov": cov}, index=[f"c{i}" for i in range(8)]),
    )
    lin = correct(source, batch_key="batch", method="linear")
    assert np.isfinite(lin).all()
    lin_cat = correct(source, batch_key="batch", method="linear", covariates=["cov"])
    assert np.isfinite(lin_cat).all()
    cb = correct(source, batch_key="batch", method="combat")
    assert np.isfinite(cb).all()
    ls = correct(source, batch_key="batch", method="location_scale", reference="a", scale=True)
    assert np.std(ls[4:, 0]) == pytest.approx(np.std(values[4:, 0]))
    ws = AnalysisWorkspace()
    ws.replace(source)
    ws.batch_correction(batch_key="batch", method="linear")
    assert np.isfinite(ws.require_data().X).all()


def test_categorical_memberships_and_feature_name_collisions():
    data = dataset()
    data.var["category"] = pd.Categorical(["one", np.nan, "two"], categories=["one", "two"])
    fig = memberships(
        data,
        group_key="group",
        groups=["a", "b"],
        composition=True,
        composition_fraction=True,
        annotation_key="category",
    )
    assert fig.data
    renamed = data.copy()
    renamed.var_names = pd.Index(["group", "observation_id", "replicate"])
    write_intensity_states(renamed, {"X": "raw"})
    bubble = group_comparison(
        renamed,
        features=["group", "observation_id"],
        group_key="group",
        groups=["a", "b"],
        kind="bubble",
    )
    assert bubble.data


def test_pls_permutation_grouped_design():
    rng = np.random.default_rng(7)
    groups = np.repeat([f"g{i}" for i in range(8)], 5)
    labels = np.repeat(["A", "B"] * 4, 5)
    signal = np.where(labels == "A", 1.0, -1.0)[:, None] * np.array([[2.0, -1.5, 0.5, 0.1]])
    x = signal + rng.normal(0, 0.5, size=(40, 4))
    adata = AnnData(
        x,
        obs=pd.DataFrame({"group": groups, "label": labels}, index=[f"c{i}" for i in range(40)]),
        var=pd.DataFrame(index=[f"f{i}" for i in range(4)]),
    )
    analyzer = SupervisedAnalyzer(adata, "label", group_key="group", random_state=42)
    analyzer.evaluate(model="plsda", test_size=0.25, cv=2)
    perm_fig = pls_permutation(analyzer, repetitions=9, seed=42)
    assert perm_fig.data
