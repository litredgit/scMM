"""Strict contracts for scientific controls; algorithms use the shared application layer."""

from typing import Any, Literal

from pydantic import ConfigDict, Field, ValidationError, field_validator, model_validator

from .schemas import RequestModel, RevisionRequest

ColorScale = Literal["Viridis", "Cividis", "Plasma", "Inferno", "Turbo", "RdBu", "PuOr"]
Palette = Literal["scMM", "Plotly", "Safe", "Dark24"]
ColorTransform = Literal["linear", "log1p", "symlog"]


class Controls(RequestModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class PlotScope(Controls):
    group_key: str = "group"
    groups: list[str] | None = Field(default=None, max_length=5000)
    sample_key: str = "sample"
    samples: list[str] | None = Field(default=None, max_length=5000)


class ScopedPlot(Controls):
    scope: PlotScope | None = None


class Parameters(RevisionRequest):
    parameters: dict[str, Any]
    sample_id: str | None = None
    strategy: Literal["shared", "independent", "list"] | None = None
    merge_ppm: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    auto_ranges: bool | None = None
    cell_type: str | None = None


class SampleRequest(RevisionRequest):
    sample_id: str


class PreviewRequest(SampleRequest):
    parameters: dict[str, Any] | None = None
    prepared_path: str | None = None
    excluded: dict[str, list[float]] = Field(default_factory=dict)
    max_zero_frac: float | None = Field(default=None, ge=0, le=1)


class PreviewCollect(RevisionRequest):
    job_id: str


class RawPlot(Controls):
    sample_id: str
    kind: Literal["tic", "eic", "sum", "single"]
    ms_level: int = Field(default=1, ge=1)
    rt_range: list[float] | None = Field(default=None, min_length=2, max_length=2)
    mz_range: list[float] = Field(
        default_factory=lambda: [100.0, 1000.0], min_length=2, max_length=2
    )
    references: list[float] = Field(default_factory=list, max_length=100)
    eic_method: Literal[
        "configured", "assigned_centroid", "nearest_centroid", "profile_window", "profile_linear"
    ] = "profile_window"
    ppm: float = Field(default=10.0, gt=0)
    scan_index: int = Field(default=0, ge=0)
    fast: bool = True
    bins: int = Field(default=20000, ge=2, le=1000000)
    resolution: float = Field(default=35000.0, gt=0)
    points_per_fwhm: float = Field(default=3.0, gt=0)
    normalize: bool = False


class LockMassQc(RevisionRequest):
    sample_id: str = Field(min_length=1)
    masses: list[float] = Field(min_length=1, max_length=12)
    search_ppm: float = Field(default=20, gt=0, le=200)
    agreement_ppm: float = Field(default=3, ge=0, le=50)
    min_hits: int = Field(default=1, ge=1, le=12)
    min_intensity: float = Field(default=0, ge=0, allow_inf_nan=False)
    rt_range: list[float] | None = Field(default=None, min_length=2, max_length=2)


class RawDiagnostic(Controls):
    revision: int = Field(ge=0)
    sample_id: str
    signal: Literal["tic", "eic"]
    baseline: Literal["zero", "median"]
    window: int | None = Field(default=None, ge=3, le=1001)
    references: list[float] = Field(default_factory=list, max_length=8)
    ppm: float = Field(default=10.0, gt=0)
    ms_level: int = Field(default=1, ge=1)
    rt_range: list[float] | None = Field(default=None, min_length=2, max_length=2)
    lam: float = Field(default=0.5, ge=0)
    tau: float = Field(default=2.0, ge=0)
    sigma_min: float = Field(default=1e-3, gt=0)
    max_iter: int = Field(default=50, ge=1, le=1000)
    rank_tol: float = Field(default=1e-6, gt=0)
    rank_max_iter: int = Field(default=100, ge=1, le=1000)


class BatchRequest(RevisionRequest):
    path: str


class MzListUpload(RevisionRequest):
    filename: str = Field(min_length=1, max_length=255)
    name: str = Field(default="", max_length=100)
    content: str = Field(min_length=1, max_length=2_000_000)


class FeatureSource(RevisionRequest):
    strategy: Literal["shared", "independent", "list"]
    list_id: str | None = Field(default=None, max_length=100)


class MzListExpression(RevisionRequest):
    name: str = Field(min_length=1, max_length=100)
    list_ids: list[str] = Field(min_length=2, max_length=12)
    expression: str = Field(min_length=1, max_length=180)
    ppm: float = Field(ge=0, le=1000)


class BatchSpectrum(BatchRequest):
    sample_id: str | None = None


class SaveBatchMzList(BatchSpectrum):
    name: str = Field(min_length=1, max_length=100)


class CompareBatches(RevisionRequest):
    path_a: str
    path_b: str


class StartBatch(RevisionRequest):
    retry_path: str | None = None
    prepare_only: bool = False
    prepared_path: str | None = None
    excluded: dict[str, list[float]] = Field(default_factory=dict)
    max_zero_frac: float | None = Field(default=None, ge=0, le=1)


class ReviewBatch(BatchRequest):
    ids: list[str] = Field(min_length=1)
    compare: bool = False


class Operation(RevisionRequest):
    operation: Literal[
        "subset",
        "filter",
        "normalize",
        "impute",
        "batch_correction",
        "remove_outliers",
        "restore",
        "reset",
        "reduce",
        "cluster",
        "differential",
        "markers",
        "network",
        "train",
        "explain_shap",
        "save_latent",
    ]
    options: dict[str, Any] = Field(default_factory=dict)
    preview: bool = False


class Filter(Controls):
    min_total: float = Field(default=0.0, ge=0)
    min_detected: float = Field(default=0.2, ge=0, le=1)
    min_feature_fraction: float = Field(default=0.2, ge=0, le=1)


class Subset(Controls):
    cell_ids: list[str] | None = Field(default=None, min_length=1)
    feature_ids: list[str] | None = Field(default=None, min_length=1)


class Normalize(Controls):
    method: Literal["total", "max", "pqn", "zscore", "log", "minmax", "quantile"]
    scale: float = Field(default=1.0, gt=0)
    axis: Literal[0, 1] | None = None
    reference: Literal["median", "mean"] = "median"

    @model_validator(mode="before")
    @classmethod
    def reject_legacy_pseudo(cls, value):
        if isinstance(value, dict) and "pseudo" in value:
            raise ValueError("对数变换已改用 log1p(X)。请移除旧参数 pseudo 后重试。")
        return value

    @field_validator("axis", mode="before")
    @classmethod
    def strict_axis(cls, value):
        if value is not None and type(value) is not int:
            raise ValueError("axis must be an integer 0 or 1")
        return value


class Impute(Controls):
    method: Literal["mean", "median", "most_frequent", "knn"] = "median"
    n_neighbors: int = Field(default=5, ge=1)
    weights: Literal["uniform", "distance"] = "uniform"


class BatchCorrection(Controls):
    method: Literal["location_scale", "linear", "combat"] = "linear"
    batch_key: str = Field(min_length=1)
    layer: str | None = None
    covariates: list[str] = Field(default_factory=list, max_length=20)
    reference: str | None = None
    scale: bool = False


class Outliers(Controls):
    contamination: float = Field(default=0.05, gt=0, le=0.5)
    random_state: int = Field(default=42, ge=0, le=2147483647)

    n_estimators: int = Field(default=100, ge=1, le=10000)
    max_samples: str | int | float = "auto"
    max_features: str | int | float = 1.0
    bootstrap: bool = False


class Restore(Controls):
    layer: str


class Reduction(Controls):
    method: Literal["pca", "umap", "tsne", "isomap", "lle"]
    store_key: str = Field(min_length=1, max_length=200)
    use_rep: str = "X"
    n_components: int = Field(default=2, ge=1, le=1000)
    scale: bool = False
    random_state: int = Field(default=42, ge=0, le=2147483647)
    n_neighbors: int = Field(default=15, ge=2)
    perplexity: float = Field(default=30.0, ge=1)
    pca_components: int | None = Field(default=None, ge=1)
    whiten: bool = False
    min_dist: float = Field(default=0.3, ge=0, le=1)
    metric: Literal["euclidean", "manhattan", "cosine"] = "euclidean"
    learning_rate: float | Literal["auto"] = "auto"
    max_iter: int = Field(default=1000, ge=250)


class Cluster(Controls):
    method: Literal["kmeans", "hierarchical", "dbscan", "leiden", "louvain"]
    use_rep: str = "X"
    key: str = Field(default="clusters", min_length=1, max_length=200)
    n_clusters: int = Field(default=3, ge=2)
    n_neighbors: int = Field(default=15, ge=1)
    random_state: int = Field(default=42, ge=0, le=2147483647)
    eps: float = Field(default=0.5, gt=0)
    min_samples: int = Field(default=5, ge=1)
    resolution: float = Field(default=1.0, gt=0)
    n_init: int = Field(default=10, ge=1)
    max_iter: int = Field(default=300, ge=1)
    tol: float = Field(default=1e-4, ge=0)
    linkage: Literal["ward", "complete", "average", "single"] = "ward"
    metric: Literal["euclidean", "manhattan", "cosine"] = "euclidean"
    n_iterations: int = Field(default=2, ge=-1)
    threshold: float = Field(default=1e-7, ge=0)
    max_level: int | None = Field(default=None, ge=1)


class Markers(Controls):
    group_key: str
    method: Literal["mannwhitney", "welch", "ttest", "classifier"] = "mannwhitney"
    layer: str | None = None
    effect_layer: str | None = None
    test_layer: str | None = None


class Differential(Markers):
    method: Literal["mannwhitney", "welch", "ttest"] = "mannwhitney"
    group_a: str
    group_b: str


class Network(Controls):
    method: Literal["pearson", "spearman", "kendall"] = "pearson"
    min_abs_correlation: float = Field(default=0.7, ge=0, le=1)
    top_features: int = Field(default=50, ge=1, le=1000)
    layer: str | None = None


class Train(Controls):
    label_key: str
    group_key: str | None = None
    layer: str | None = None
    model: Literal["logistic", "lda", "plsda", "random_forest"] = "logistic"
    cv: int = Field(default=5, ge=2, le=100)
    test_size: float = Field(default=0.2, gt=0, lt=1)
    calibration_bins: int = Field(default=10, ge=2, le=1000)
    smote: bool = False
    model_params: dict[str, Any] = Field(default_factory=dict)
    random_state: int = Field(default=42, ge=0, le=2147483647)

    @model_validator(mode="after")
    def valid_model_parameters(self):
        from scMM.analysis.model_parameters import model_parameters

        model_parameters(self.model, self.model_params)
        return self


class Shap(Controls):
    max_background: int = Field(default=100, ge=1, le=1000)
    max_samples: int = Field(default=100, ge=1, le=1000)
    seed: int = Field(default=42, ge=0, le=2147483647)


class Latent(Controls):
    key: str = Field(min_length=1, max_length=200)


class Invalidate(RevisionRequest):
    names: list[Literal["differential", "markers", "network", "supervised", "shap"]]


class TargetCorrelations(Controls):
    target: str
    layer: str | None = None
    method: Literal["pearson", "spearman", "kendall"] = "pearson"
    include_zeros: bool = True
    label_count: int = Field(default=10, ge=0, le=100)


class Association(Controls):
    x: str
    y: str
    layer: str | None = None
    replicate_key: str | None = None
    permutations: int = Field(default=0, ge=0, le=10000)
    confidence: float = Field(default=0.95, gt=0, lt=1)
    seed: int = Field(default=42, ge=0)
    include_zeros: bool = True
    method: Literal["pearson", "spearman", "kendall"] = "pearson"
    style: Literal["scatter", "hexbin", "contour"] = "scatter"
    x_margin: Literal["none", "histogram", "kde"] = "none"
    y_margin: Literal["none", "histogram", "kde"] = "none"
    bins: int = Field(default=35, ge=8, le=100)
    kde_bandwidth: float = Field(default=1.0, ge=0.1, le=5)
    contour_bandwidth: float = Field(default=1.2, ge=0.2, le=8)
    contour_levels: int = Field(default=8, ge=2, le=24)
    contour_cutoff: float = Field(default=0.07, ge=0.01, le=0.6)
    contour_fill: bool = True
    show_points: bool = True
    group_key: str | None = None
    groups: list[str] = Field(default_factory=list, max_length=12)


class SetComparison(Controls):
    entity: Literal["feature", "candidate"] = "feature"
    group_key: str
    groups: list[str] = Field(min_length=2, max_length=20)
    layer: str | None = None
    intensity_threshold: float = Field(default=0.0, ge=0)
    detection_rate: float = Field(default=0.0, ge=0, le=1)
    annotation_key: str | None = None
    kind: Literal["upset", "venn"] = "upset"
    top: int = Field(default=30, ge=1, le=200)
    composition: bool = False
    composition_fraction: bool = False


class GroupComparison(Controls):
    features: list[str] = Field(min_length=1, max_length=24)
    group_key: str = Field(min_length=1)
    groups: list[str] = Field(min_length=2, max_length=12)
    control: str | None = None
    layer: str | None = None
    detection_layer: str | None = None
    replicate_key: str | None = None
    kind: Literal["bubble", "forest"] = "forest"
    confidence: float = Field(default=0.95, gt=0, lt=1)


class PcaLoadings(Controls):
    embedding: str = Field(min_length=1)
    x_component: int = Field(default=1, ge=1)
    y_component: int | None = Field(default=None, ge=1)
    label_key: str | None = None
    top: int = Field(default=12, ge=1, le=100)


class ClusterDiagnostics(Controls):
    cluster_key: str = Field(min_length=1)
    reference: str | None = None
    view: Literal["profile", "reference", "scan", "stability"] = "profile"
    parameter: Literal["n_clusters", "n_neighbors", "eps", "min_samples", "resolution"] | None = (
        None
    )
    candidates: list[float] = Field(default_factory=list, max_length=12)
    repeats: int = Field(default=0, ge=0, le=12)
    seed: int = Field(default=42, ge=0, le=2147483647)


class Wgcna(Controls):
    layer: str | None = None
    sample_key: str = ""
    top_features: int = Field(default=300, ge=3, le=500)
    method: Literal["pearson", "spearman"] = "pearson"
    network: Literal["signed", "signed hybrid", "unsigned"] = "signed"
    power: int = Field(default=0, ge=0, le=40)
    min_module_size: int = Field(default=10, ge=2, le=500)
    deep_split: int = Field(default=2, ge=0, le=4)
    merge_height: float = Field(default=0.25, ge=0, le=2)
    view: Literal["power", "tree", "tom", "eigengenes", "traits", "network"] = "power"
    traits: list[str] = Field(default_factory=list, max_length=5)


class ClusterTrajectory(Controls):
    embedding: str = Field(min_length=1)
    cluster_key: str = Field(min_length=1)
    root: str = Field(min_length=1)
    max_edge: float = Field(default=0, ge=0, allow_inf_nan=False)
    anchors: list[str] = Field(default_factory=list, max_length=100)


class ModelEffects(Controls):
    output: int = Field(default=0, ge=0)
    top: int = Field(default=20, ge=1, le=100)


class PertpyPlot(Controls):
    condition: str = Field(min_length=1)
    control: str = Field(min_length=1)
    group_names: list[str] = Field(min_length=2, max_length=12)
    task: Literal["space", "distance", "latent", "composition"] = "space"
    mode: Literal["CentroidSpace", "PseudobulkSpace", "DistanceSpace", "PCA", "LDA", "UMAP"] = (
        "CentroidSpace"
    )
    layer: str | None = None
    replicate_key: str | None = None
    subgroup_key: str | None = None
    reference: str | None = None
    seed: int = Field(default=42, ge=0, le=2147483647)


class PlsPermutation(Controls):
    repetitions: int = Field(default=19, ge=9, le=99)
    seed: int = Field(default=42, ge=0, le=2147483647)


class Plot(RevisionRequest):
    kind: Literal[
        "msms_evidence",
        "target_correlations",
        "association",
        "set_comparison",
        "pca_loadings",
        "cluster_diagnostics",
        "group_comparison",
        "wgcna",
        "cluster_trajectory",
        "model_effects",
        "pls_permutation",
        "pertpy",
        "embedding",
        "volcano",
        "violin",
        "network_plot",
        "shap_plot",
        "roc",
        "pr",
        "calibration",
        "confusion",
        "heatmap",
        "feature_scatter",
        "feature_embedding",
        "stability",
        "time_plot",
        "shap_beeswarm",
        "shap_waterfall",
        "shap_dependence",
    ]
    options: dict[str, Any] = Field(default_factory=dict)


class TimePalantir(Controls):
    key: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,47}$")
    root_cell_id: str = Field(min_length=1)
    input_representation: str = Field(min_length=1)
    terminal_cell_ids: list[str] | None = None
    layer: str | None = None
    n_diff_components: int = Field(default=10, ge=2, le=100)
    knn: int = Field(default=30, ge=3)
    num_waypoints: int = Field(default=500, ge=3)
    scale_components: bool = True
    max_iterations: int = Field(default=25, ge=1, le=1000)
    seed: int = Field(default=42, ge=0, le=4294967295)
    use_early_cell_as_start: bool = True


class TimeTrajectory(Controls):
    key: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,47}$")
    coordinate_key: str = Field(min_length=1)
    time_key: str = Field(min_length=1)
    time_kind: Literal["acquisition_seconds", "normalized_time", "experimental_time", "pseudotime"]
    unit: str = Field(min_length=1, max_length=80)
    branch_probability_key: str | None = None
    window_size: int = Field(default=100, ge=1, le=5000)
    step_size: int = Field(default=50, ge=1, le=5000)
    min_cells_per_window: int = Field(default=5, ge=1, le=5000)


class TimeVelocity(Controls):
    key: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,47}$")
    time_key: str = Field(min_length=1)
    time_kind: Literal["acquisition_seconds", "normalized_time", "experimental_time", "pseudotime"]
    unit: str = Field(min_length=1, max_length=80)
    layer: str | None = Field(default=None, min_length=1)
    window_size: int = Field(default=100, ge=2, le=5000)
    step_size: int = Field(default=50, ge=1, le=5000)


class TimeTrends(Controls):
    key: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,47}$")
    time_key: str = Field(min_length=1)
    time_kind: Literal["acquisition_seconds", "normalized_time", "experimental_time", "pseudotime"]
    unit: str = Field(min_length=1, max_length=80)
    layer: str | None = Field(default=None, min_length=1)
    features: list[str] = Field(default_factory=list, max_length=5000)
    feature_name_key: str | None = Field(default=None, min_length=1)
    kernel_stat: Literal["median", "mean", "sum"] = "median"
    window_size: int = Field(default=100, ge=1, le=5000)
    step_size: int = Field(default=50, ge=1, le=5000)


class TimeTrendClusters(Controls):
    key: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,47}$")
    trend_key: str = Field(min_length=1)
    metric: Literal["cosine", "correlation", "euclidean", "sqeuclidean"] = "correlation"
    cluster_method: Literal["leiden", "louvain", "kmeans", "agglomerative"] = "leiden"
    top_k: int | None = Field(default=None, ge=1, le=500)
    seed: int = Field(default=0, ge=0, le=2147483647)
    n_clusters: int = Field(default=5, ge=1, le=500)
    n_neighbors: int = Field(default=10, ge=1, le=499)
    resolution: float = Field(default=1.0, gt=0, allow_inf_nan=False)
    linkage: Literal["average", "complete", "single", "ward"] = "average"


class TimeOperation(RevisionRequest):
    operation: Literal["palantir", "trajectory", "velocity", "trends", "trend_clusters"]
    options: dict[str, Any]


class TimePlot(Controls):
    key: str
    coordinate_key: str | None = None
    plot_top_n: int = Field(default=30, ge=1, le=500)
    display_standardize: bool = True
    trend_feature: str | None = None
    trend_style: Literal["scatter", "hexbin", "contour"] = "scatter"
    branch: str | None = None
    cluster_heatmaps: bool = False


class ConfusionPlot(Controls):
    normalize: bool = False


class StabilityPlot(Controls):
    source_key: str = Field(min_length=1)
    feature: str = Field(min_length=1)
    time_kind: Literal["acquisition_seconds", "normalized_time", "pseudotime", "stored_order"]
    time_key: str | None = None
    bins: int = Field(default=10, ge=2, le=100)
    layer: str | None = None


class FeatureEmbeddingPlot(Controls):
    features: list[str] = Field(default_factory=list, max_length=500)
    layer: str | None = None
    metric: Literal["pearson", "euclidean"] = "pearson"
    name_key: str | None = None
    class_key: str | None = None
    n_neighbors: int | None = Field(default=None, ge=2)
    min_dist: float = Field(default=0.1, ge=0, le=1)
    random_state: int = Field(default=42, ge=0, le=2147483647)


class FeatureScatterPlot(ScopedPlot):
    feature_a: str = Field(min_length=1)
    feature_b: str = Field(min_length=1)
    layer: str | None = None
    color_key: str | None = None
    regression: bool = True


class HeatmapPlot(ScopedPlot):
    linkage_method: Literal["average", "complete", "single", "ward"] = "average"
    distance: Literal["euclidean", "cityblock", "cosine", "correlation"] = "euclidean"
    aggregate_method: Literal["mean", "median", "sum"] = "mean"
    features: list[str] = Field(min_length=1, max_length=1000)
    layer: str | None = None
    group_key: str | None = None
    sample_key: str | None = None
    equal_samples: bool = False
    zscore: bool = True
    cluster_rows: bool = True
    cluster_columns: bool = True
    colorscale: ColorScale = "RdBu"
    color_min: float | None = None
    color_max: float | None = None


class ShapPlot(Controls):
    color_feature: str | None = None
    class_index: int = Field(default=0, ge=0)
    cell_index: int = Field(default=0, ge=0)
    feature: str | None = None
    top: int = Field(default=20, ge=1, le=100)


class EmbeddingPlot(ScopedPlot):
    key: str
    color: str | None = None
    dimensions: list[int] = Field(default_factory=lambda: [1, 2], min_length=2, max_length=3)
    colorscale: ColorScale = "Viridis"
    palette: Palette = "scMM"
    transform: ColorTransform = "linear"
    linthresh: float = Field(default=1.0, gt=0, allow_inf_nan=False)
    color_layer: str | None = None


class QCPlot(RevisionRequest):
    kind: Literal["distribution", "sample_correlation"]
    group_key: str = Field(min_length=1)
    layer: str | None = None
    metric: str = "detected_features"
    bins: int = Field(default=40, ge=5, le=200)
    relative: bool = True
    palette: Palette = "scMM"
    aggregate: Literal["mean", "median"] = "mean"
    colorscale: ColorScale = "RdBu"
    square: bool = False


class CellSpectra(RevisionRequest):
    cells: list[str] = Field(min_length=1, max_length=2)
    source: Literal["matrix", "apex", "window"] = "matrix"
    normalization: Literal["raw", "max", "tic"] = "raw"
    mirror: bool = False
    average: bool = False
    measurement: str = ""
    layer: str = ""
    batch_path: str = ""
    sample_id: str = ""
    preview_artifact: str = ""
    apex_scan: int | None = Field(default=None, ge=0)


class FigureData(Controls):
    figure: dict[str, Any]


class FigureIdentity(Controls):
    metadata: dict[str, Any]


class FigurePDF(Controls):
    identity: dict[str, Any] = Field(default_factory=dict)
    svg: str = Field(max_length=32 * 1024**2)
    width_mm: float = Field(default=89, ge=20, le=600)
    height_mm: float = Field(default=65, ge=20, le=600)
    font_family: Literal["Arial"] | None = None


class BatchSignal(RevisionRequest):
    show_tic: bool = False
    path: str
    sample_id: str


class CellWindows(RevisionRequest):
    sample_id: str
    input_identity: dict[str, Any]


class VolcanoPlot(Controls):
    manual_labels: list[str] = Field(default_factory=list, max_length=100)
    fdr: float = Field(default=0.05, ge=0, le=1)
    fold_change: float = Field(default=1.0, ge=0)
    labels: int = Field(default=10, ge=0, le=100)
    order: Literal["fdr", "effect", "p_value", "intensity"] = "fdr"


class ViolinPlot(ScopedPlot):
    features: list[str] = Field(max_length=12)
    hide_zero: bool = False
    columns: int = Field(default=3, ge=1, le=3)


class Export(RevisionRequest):
    root: str
    directory: str = "."
    filename: str


class ViewSettings(RevisionRequest):
    analysis: dict[str, Any]
    legend: Literal["right", "top_left", "top_right", "bottom_left", "bottom_right", "hidden"] = (
        "right"
    )


class SavedPlan(RevisionRequest):
    root: str
    path: str
    scope: Literal["snapshots", "previews", "exports", "batches"] | None = None


class RetentionPlan(SavedPlan):
    min_age_days: int | None = Field(default=None, ge=0, strict=True)
    keep_latest: int | None = Field(default=None, ge=0, strict=True)


class RetentionSchedule(RetentionPlan):
    interval_minutes: int = Field(ge=1, le=525600, strict=True)


class ExecutePlan(RevisionRequest):
    token: str


class RestoreTrash(RevisionRequest):
    entry: str


class Preferences(Controls):
    presets: dict[str, float]
    selected: str


OPERATIONS = {
    "batch_correction": BatchCorrection,
    "subset": Subset,
    "filter": Filter,
    "normalize": Normalize,
    "impute": Impute,
    "remove_outliers": Outliers,
    "restore": Restore,
    "reset": Controls,
    "reduce": Reduction,
    "cluster": Cluster,
    "differential": Differential,
    "markers": Markers,
    "network": Network,
    "train": Train,
    "explain_shap": Shap,
    "save_latent": Latent,
}
PLOTS = {
    "pertpy": PertpyPlot,
    "model_effects": ModelEffects,
    "pls_permutation": PlsPermutation,
    "cluster_trajectory": ClusterTrajectory,
    "wgcna": Wgcna,
    "group_comparison": GroupComparison,
    "pca_loadings": PcaLoadings,
    "cluster_diagnostics": ClusterDiagnostics,
    "target_correlations": TargetCorrelations,
    "association": Association,
    "set_comparison": SetComparison,
    "time_plot": TimePlot,
    "confusion": ConfusionPlot,
    "heatmap": HeatmapPlot,
    "feature_scatter": FeatureScatterPlot,
    "feature_embedding": FeatureEmbeddingPlot,
    "stability": StabilityPlot,
    "shap_plot": ShapPlot,
    "shap_beeswarm": ShapPlot,
    "shap_waterfall": ShapPlot,
    "shap_dependence": ShapPlot,
    "embedding": EmbeddingPlot,
    "volcano": VolcanoPlot,
    "violin": ViolinPlot,
}


def options_for(model, options):
    try:
        return model.model_validate(options).model_dump()
    except ValidationError as exc:
        from fastapi.exceptions import RequestValidationError

        raise RequestValidationError(exc.errors()) from exc


class Presentation(RevisionRequest):
    key: str = Field(min_length=1, max_length=200)
    position: (
        Literal["right", "top_left", "top_right", "bottom_left", "bottom_right", "hidden"] | None
    ) = None
    order: list[str] | None = Field(default=None, max_length=5000)


class MatrixDownload(RevisionRequest):
    preview: Literal["random", "strongest", "first"] | None = None
    batch_path: str | None = None
    source: Literal["extracted", "current"]
    labels: dict[str, str] = Field(default_factory=dict, max_length=10000)


class SelectionLabel(RevisionRequest):
    name: str = Field(min_length=1, max_length=64)
    axis: Literal["cell", "feature"] = "cell"
    mode: Literal["ids", "detection", "outliers", "polygon", "toggle"] = "ids"
    ids: list[str] | None = Field(default=None, max_length=1000000)
    threshold: float = Field(default=0.1, ge=0, le=1)
    source_file: str | None = None
    x: str | None = None
    y: str | None = None
    polygon: list[list[float]] | None = Field(default=None, max_length=1000)
    invert: bool = False
    enabled: bool = True
    contamination: float = Field(default=0.05, gt=0, le=0.5)
    seed: int = Field(default=42, ge=0)


class AnnotationTable(RevisionRequest):
    source: str = Field(default="", max_length=100)
    content: str = Field(max_length=10_000_000)
    format: Literal["csv", "tsv"] = "csv"
    header: bool = True
    transpose: bool = False
    mapping: dict[str, str]
    source_key: str = ""
    target_key: str = "feature_id"
    mode: Literal["key", "position"] = "key"
    ppm: float = Field(default=5.0, gt=0, le=1000)
    row_positions: list[int] | None = Field(default=None, max_length=1000000)
    clear_unmatched: bool = False


class MSMSSearch(RevisionRequest):
    source: str = Field(default="", max_length=100)
    measured: str = Field(default="", max_length=10_000_000)
    acquisition_sample: str = Field(default="", max_length=100)
    scan_start: int = Field(default=0, ge=0)
    scan_end: int | None = Field(default=None, ge=0)
    unknown_spectrum_type: Literal["", "centroid", "profile"] = ""
    library: str = Field(max_length=10_000_000)
    measured_format: Literal["mgf", "msp"] = "mgf"
    library_format: Literal["mgf", "msp"] = "mgf"
    precursor_ppm: float = Field(default=10.0, gt=0, le=1000)
    fragment_ppm: float = Field(default=20.0, gt=0, le=1000)
    minimum_score: float = Field(default=0.5, ge=0, le=1)
    minimum_matches: int = Field(default=3, ge=1)
    sample_pool: str = Field(min_length=1, max_length=1000)
    polarity: Literal["positive", "negative"]
    collision_energy: str = Field(default="", max_length=200)
    instrument: str = Field(default="", max_length=200)


class AnnotationEvidenceTarget(Controls):
    source: str = Field(min_length=1, max_length=100)
    kind: Literal["feature", "candidate", "ec"]
    id: str = Field(min_length=1, max_length=1000)
    version: str = Field(default="", max_length=100)
    feature_id: str = Field(default="", max_length=1000)


class AnnotationEvidenceLink(RevisionRequest):
    target: AnnotationEvidenceTarget
    record_id: str = Field(min_length=1, max_length=100)
    row: int | None = Field(default=None, ge=0)
    decision: Literal["linked", "withdrawn"] = "linked"
    reason: str = Field(default="", max_length=2000)


class AnnotationEvidenceImport(RevisionRequest):
    source_name: str = Field(min_length=1, max_length=200)
    scope: str = Field(min_length=1, max_length=1000)
    kind: Literal[
        "blank", "standard", "bulk_msms", "experience", "literature", "user_review", "tracer"
    ]
    format: Literal["json", "mgf", "msp", "text"]
    content: str = Field(min_length=1, max_length=10_000_000)


class SelectionPlot(RevisionRequest):
    x: str
    y: str
    color_mode: Literal["status", "numeric", "density"] = "status"
    color: str | None = None
    colorscale: ColorScale = "Viridis"
    palette: Palette = "scMM"
    transform: ColorTransform = "linear"
    linthresh: float = Field(default=1.0, gt=0, allow_inf_nan=False)
