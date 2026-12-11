"""Isolated worker for the Pertpy methods adapted from SCMM-GUI 0.4.0."""

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.spatial.distance import pdist, squareform
from sklearn.decomposition import PCA
from sklearn.preprocessing import StandardScaler


def _pcoa(distances):
    squared = distances**2
    centered = squared - squared.mean(axis=0) - squared.mean(axis=1, keepdims=True) + squared.mean()
    values, vectors = np.linalg.eigh(-0.5 * centered)
    order = np.argsort(values)[::-1]
    positive = order[
        values[order] > np.finfo(float).eps * max(abs(values).max(), 1.0) * len(values)
    ]
    plot_dims = positive[:2]
    return vectors[:, plot_dims] * np.sqrt(values[plot_dims])


def condition_space(data, pertpy, options):
    method = options["method"]
    conditions = options["conditions"]
    if method == "DistanceSpace":
        result = pertpy.tl.DistanceSpace().compute(
            data,
            target_col="condition",
            metric=options["metric"],
            embedding_key="input",
            groups=conditions,
            n_jobs=1,
        )
    elif method == "CentroidSpace":
        result = pertpy.tl.CentroidSpace().compute(
            data, target_col="condition", embedding_key="input", keep_obs=False
        )
    elif method == "PseudobulkSpace":
        result = pertpy.tl.PseudobulkSpace().compute(
            data, target_col="condition", mode=options["statistic"]
        )
    else:
        raise ValueError(f"Unsupported condition space method: {method}")
    columns = result.var_names if method == "DistanceSpace" else data.var_names
    if result.n_vars != len(columns) or (
        method == "PseudobulkSpace" and not result.var_names.equals(columns)
    ):
        raise ValueError("Pertpy returned an inconsistent feature axis.")
    profile = pd.DataFrame(
        np.asarray(result.X, dtype=float),
        index=result.obs["condition"].astype(str),
        columns=columns,
    )
    if method == "DistanceSpace":
        profile = profile.loc[conditions, conditions]
        matrix = profile.to_numpy()
        if not np.isfinite(matrix).all() or (matrix < -1e-10).any():
            raise ValueError("PCoA requires finite, nonnegative distances. Choose another metric.")
        distances = profile
        coords = _pcoa(matrix.clip(min=0))
    else:
        profile = profile.loc[conditions]
        if options["center"]:
            profile = profile.sub(profile.loc[options["control"]], axis=1)
        matrix = profile.to_numpy()
        geometry = StandardScaler().fit_transform(matrix) if options["scale"] else matrix
        distances = pd.DataFrame(squareform(pdist(geometry)), index=conditions, columns=conditions)
        coords = PCA(n_components=min(2, len(conditions) - 1, geometry.shape[1])).fit_transform(
            geometry
        )
    axes = ["PCoA1", "PCoA2"] if method == "DistanceSpace" else ["PC1", "PC2"]
    if coords.shape[1] < 2:
        coords = np.pad(coords, [(0, 0), (0, 2 - coords.shape[1])])
    return {
        "profile": profile,
        "space_distances": distances,
        "condition_coordinates": pd.DataFrame(coords, index=conditions, columns=axes),
    }


def latent_space(data, pertpy, options):
    from sklearn.discriminant_analysis import LinearDiscriminantAnalysis

    pertpy.tl.Mixscape().perturbation_signature(
        data, "condition", options["control"], ref_selection_mode="split_by", split_by="stratum"
    )
    signatures = -np.asarray(data.layers["X_pert"])
    if not np.isfinite(signatures).all() or not np.any(np.ptp(signatures, axis=0)):
        raise ValueError(
            "The control-relative signatures need finite values and at least one varying feature."
        )
    values = StandardScaler().fit_transform(signatures) if options["scale"] else signatures
    method, dimensions = options["method"], options["dimensions"]
    if method == "LDA":
        from collections import Counter

        labels = data.obs["condition"].astype(str).to_numpy()
        if min(Counter(labels).values()) < 2:
            raise ValueError("LDA requires at least two cells per perturbation condition.")
        limit = min(dimensions, len(options["conditions"]) - 1, values.shape[1])
        coordinates = LinearDiscriminantAnalysis(n_components=limit).fit_transform(values, labels)
    elif method == "UMAP":
        from umap import UMAP

        if len(values) < 4:
            raise ValueError("UMAP requires at least four cells. Use PCA for smaller datasets.")
        if values.shape[1] > 50 and len(values) > 50:
            values = PCA(n_components=50, random_state=options["seed"]).fit_transform(values)
        coordinates = UMAP(
            n_components=min(dimensions, len(values) - 1),
            n_neighbors=min(options["umap_neighbors"], len(values) - 1),
            min_dist=options["min_dist"],
            random_state=options["seed"],
            n_jobs=1,
            init="random",
        ).fit_transform(values)
    elif method == "PCA":
        limit = min(dimensions, len(values) - 1, values.shape[1])
        coordinates = PCA(n_components=limit, random_state=options["seed"]).fit_transform(values)
    else:
        raise ValueError(f"Unsupported latent space method: {method}")
    if not np.isfinite(coordinates).all() or coordinates.shape[1] == 0:
        raise ValueError(
            "No finite latent coordinates could be estimated. Try PCA or check the input features."
        )
    return coordinates


def fit_sccoda(pertpy, matrix, groups, options):
    from anndata import AnnData

    condition_codes = {name: f"condition_{i}" for i, name in enumerate(options["conditions"])}
    names = options["subgroups"]
    subgroup_codes = {name: f"subgroup_{i}" for i, name in enumerate(names)}
    labels = [condition_codes[name] for name in groups]
    obs = pd.DataFrame(
        {"condition": pd.Categorical(labels, categories=list(condition_codes.values()))},
        index=[str(i) for i in range(len(labels))],
    )
    work = AnnData(
        X=matrix.astype(float), obs=obs, var=pd.DataFrame(index=list(subgroup_codes.values()))
    )
    ref = options["reference"]
    if ref is not None and ref not in subgroup_codes:
        raise ValueError(
            "Select an observed subgroup for the reference or use automatic selection."
        )
    model = pertpy.tl.Sccoda()
    model.prepare(
        work, formula="condition", reference_cell_type=subgroup_codes.get(ref, "automatic")
    )
    model.run_nuts(
        work, num_warmup=options["warmup"], num_samples=options["draws"], rng_key=options["seed"]
    )
    model.set_fdr(work, est_fdr=options["fdr"])
    effects = model.get_effect_df(work).copy()
    effects["credible"] = model.credible_effects(work).reindex(effects.index)
    effects = effects.reset_index()
    condition_names = {f"condition[T.{code}]": name for name, code in condition_codes.items()}
    subgroup_names = {code: name for name, code in subgroup_codes.items()}
    effects.iloc[:, 0] = effects.iloc[:, 0].map(condition_names)
    effects.iloc[:, 1] = effects.iloc[:, 1].map(subgroup_names)
    effects = effects.rename(
        columns={effects.columns[0]: "condition", effects.columns[1]: "subgroup"}
    )
    metadata = work.uns["scCODA_params"]
    summary = pd.DataFrame(
        {
            "reference_subgroup": [subgroup_names[metadata["reference_cell_type"]]],
            "expected_fdr": [options["fdr"]],
            "posterior_draws": [options["draws"]],
        }
    )
    return {"composition_effects": effects, "composition_fit": summary}


def _distances(data, pt, options):
    import numpy as np

    conditions = options["conditions"]
    settings = dict(groupby="condition", groups=conditions, show_progressbar=False, n_jobs=1)
    distance = pt.tl.Distance(
        metric=options["metric"], obsm_key="input", cell_wise_metric=options["cell_metric"]
    )
    matrix = distance.pairwise(data, **settings)
    if not np.isfinite(matrix.to_numpy()).all():
        raise ValueError(
            "This distance is undefined for the selected conditions. Check for constant profiles or choose another metric."
        )
    profiles = data.to_df().groupby(data.obs["condition"], observed=True).mean().loc[conditions]
    result = {
        "distances": matrix.loc[conditions, conditions],
        "signatures": profiles.sub(profiles.loc[options["control"]], axis=1),
    }
    if options["bootstrap"]:
        _, variance = distance.pairwise(
            data,
            bootstrap=True,
            n_bootstrap=options["bootstrap"],
            random_state=options["seed"],
            **settings,
        )
        result["bootstrap_sd"] = np.sqrt(variance.loc[conditions, conditions].clip(lower=0))
    if options["permutations"]:
        test = pt.tl.DistanceTest(
            options["metric"],
            n_perms=options["permutations"],
            obsm_key="input",
            correction="fdr_bh",
            cell_wise_metric=options["cell_metric"],
        )
        np.random.seed(options["seed"])
        result["tests"] = test(
            data, groupby="condition", contrast=options["control"], show_progressbar=False
        )
    return result


def run(directory):
    import anndata as ad
    import numpy as np
    import pandas as pd
    import pertpy as pt

    options = json.loads((directory / "options.json").read_text(encoding="utf-8"))
    with np.load(directory / "input.npz", allow_pickle=False) as inputs:
        groups, matrix = inputs["groups"], inputs["matrix"]
        task = options["task"]
        if task == "composition":
            result = fit_sccoda(pt, matrix, groups, options)
        else:
            obs = pd.DataFrame(
                {"condition": pd.Categorical(groups, categories=options["conditions"])},
                index=[str(i) for i in range(len(groups))],
            )
            var_names = options.get("var_names")
            var = pd.DataFrame(index=[str(name) for name in var_names]) if var_names else None
            data = ad.AnnData(X=matrix, obs=obs, var=var)
            data.obsm["input"] = matrix
            if task == "latent":
                data.obs["stratum"] = inputs["strata"]
                np.save(
                    directory / "coordinates.npy",
                    latent_space(data, pt, options),
                    allow_pickle=False,
                )
                return
            if task == "space":
                result = condition_space(data, pt, options)
            else:
                result = _distances(data, pt, options)
    for name, frame in result.items():
        frame.to_json(directory / f"{name}.json", orient="split", double_precision=15)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
