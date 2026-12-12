"""Typed annotation, review and filtering contracts."""

from typing import Literal

from pydantic import Field

from .schemas import RevisionRequest
from .workflow_schemas import Controls


class LipidNetworkOptions(Controls):
    method: Literal["spearman", "pearson"] = "spearman"
    support_all: float = Field(default=0.8, ge=0, le=1)
    support_joint: float = Field(default=0.7, ge=0, le=1)
    min_joint_cells: int = Field(default=30, ge=2)
    plot_threshold: float = Field(default=0.7, ge=0, le=1)
    consensus_fraction: float = Field(default=2 / 3, ge=0, le=1)
    min_support_samples: int = Field(default=2, ge=2)
    condition_field: str = ""
    samples: list[str] = Field(default_factory=list)
    conditions: list[str] = Field(default_factory=list)
    molecule_layer: str = "total"


class PrmTarget(Controls):
    feature_id: str = Field(min_length=1, max_length=200)
    charge: int = Field(ge=0, le=100)
    start: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    stop: float | None = Field(default=None, gt=0, allow_inf_nan=False)


class PrmSettings(Controls):
    model: Literal[
        "q_exactive",
        "q_exactive_hf",
        "q_exactive_hfx",
        "exploris_120",
        "exploris_240",
        "exploris_480",
    ]
    polarity: Literal["Positive", "Negative"]
    resolution: int = Field(gt=0)
    agc: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    max_it: int = Field(gt=0)
    isolation: float = Field(gt=0, allow_inf_nan=False)
    isolation_offset: float = Field(default=0, allow_inf_nan=False)
    hcd_mode: Literal["Normalized", "Absolute"] = "Normalized"
    hcd: list[float] = Field(min_length=1, max_length=5)
    microscans: int = Field(default=1, ge=1, le=10)
    spectrum_type: Literal["Profile", "Centroid"] = "Profile"
    runtime: float = Field(gt=0, allow_inf_nan=False)
    scheduled: bool = False
    first_mass: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    last_mass: float | None = Field(default=None, gt=0, allow_inf_nan=False)


class PrmExport(RevisionRequest):
    source: str = ""
    version: str = Field(min_length=1)
    settings: PrmSettings
    targets: list[PrmTarget] = Field(min_length=1, max_length=1000)


class LipidChartOptions(Controls):
    classification_level: Literal["CATEGORY", "MAIN_CLASS", "SUB_CLASS"] = "MAIN_CLASS"
    graph: Literal["feature", "molecule"] = "feature"
    scope: str = ""
    sign: Literal["both", "positive", "negative"] = "both"
    node_limit: int = Field(default=100, ge=1, le=2000)
    search: str = Field(default="", max_length=1000)
    category: str = ""
    focus: str = ""


class LipidOptions(Controls):
    database: str = ""
    databases: list[str] = Field(default_factory=list, max_length=16)
    mass_only: bool = False
    polarity: Literal["pos", "neg", "both"] = "pos"
    adducts: list[str] = Field(min_length=1, max_length=16)
    annotation_ppm: float = Field(default=10.0, ge=0, le=1000)
    isotope_ppm: float = Field(default=10.0, ge=0, le=1000)
    max_isotope_order: int = Field(default=3, ge=1, le=10)
    isotope_tolerance: float = Field(default=0.2, ge=0, le=1)
    min_valid_cells: int = Field(default=20, ge=1)
    intensity_layer: str = ""
    resolution: float | None = Field(default=None, gt=0, le=1e8)
    network: LipidNetworkOptions = Field(default_factory=LipidNetworkOptions)


class LipidSource(RevisionRequest):
    source: str = Field(default="", max_length=100)


class LipidRun(LipidSource):
    options: LipidOptions
    rules: dict = Field(default_factory=dict)
    label: str = Field(default="", max_length=200)


class LipidRulesImport(RevisionRequest):
    content: str = Field(max_length=5_000_000)
    format: Literal["json", "csv"] = "json"


class LipidRulesApply(LipidSource):
    version: str
    rules: dict


class LipidPreset(RevisionRequest):
    name: str = Field(min_length=1, max_length=200)
    rules: dict


class LipidActivate(LipidSource):
    version: str


class IsotopeSpectrum(LipidActivate):
    relation_id: str


class LipidSpectrum(LipidActivate):
    feature_id: str = Field(default="", max_length=1000)
    sample: str = Field(default="", max_length=1000)


class LipidSpectrumAxis(LipidSource):
    sample: str = Field(default="", max_length=1000)
    profile: bool = False


class FeatureCells(LipidSource):
    sample: str = ""
    feature_id: str
    order: Literal["intensity", "time"] = "intensity"
    offset: int = Field(default=0, ge=0)


class LipidSpectrumOverlay(LipidSpectrumAxis):
    version: str = ""
    grouping: str = ""


class LipidProfileReview(LipidActivate):
    candidate_ids: list[str] = Field(min_length=2, max_length=2)
    sample_id: str = Field(min_length=1, max_length=100)
    scan_index: int = Field(ge=0)
    fwhm: float | None = Field(default=None, gt=0, le=0.5)
    offset_ppm: float = Field(default=0, ge=-100, le=100)


class LipidReview(LipidActivate):
    grouping: str = ""
    feature_id: str | None = None
    candidate_ids: list[str] | None = Field(default=None, max_length=10000)
    relation_id: str | None = None
    relation_ids: list[str] = Field(default_factory=list, max_length=10000)
    review: Literal["pending", "accepted", "rejected"] = "pending"
    sync_related: bool = True
    annotation_name: str | None = Field(default=None, max_length=1000)


class LipidFilters(Controls):
    query: str = Field(default="", max_length=1000)
    category: str = ""
    main_class: str = ""
    sub_class: str = ""
    candidates: Literal["all", "top", "manual"] = "all"
    isotopes: Literal["all", "hide", "only"] = "all"
    review: Literal["all", "accepted"] = "all"
    adduct_mode: Literal["all", "strongest", "specified"] = "all"
    adducts: list[str] = Field(default_factory=list, max_length=8)
    include_unannotated: bool = True


class LipidSorting(Controls):
    candidate_sort: Literal[
        "recommended",
        "intensity",
        "chain_length",
        "feature_id",
        "query_mz",
        "theoretical_mz",
        "name",
        "MAIN_CLASS",
        "CATEGORY",
        "SUB_CLASS",
        "database_id",
        "formula",
        "adduct",
        "ppm_error",
        "abs_ppm_error",
        "ppm_band",
        "network_level",
        "class_score",
        "adduct_score",
        "rule_score",
    ] = "recommended"
    candidate_descending: bool = False
    relation_sort: Literal[
        "recommended",
        "intensity",
        "chain_length",
        "parent_mz",
        "isotope_mz",
        "order",
        "sample",
        "ppm_error",
        "abs_ppm_error",
        "theoretical_ratio",
        "observed_ratio",
        "valid_cells",
        "matched",
        "review",
    ] = "recommended"
    relation_descending: bool = False


class LipidQuery(LipidActivate):
    sorting: LipidSorting = Field(default_factory=LipidSorting)
    filters: LipidFilters = Field(default_factory=LipidFilters)
    feature_id: str = ""
    offset: int = Field(default=0, ge=0)
    feature_offset: int = Field(default=0, ge=0)
    relation_offset: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=500)


class LipidCharts(LipidActivate):
    filters: LipidFilters = Field(default_factory=LipidFilters)
    view: LipidChartOptions = Field(default_factory=LipidChartOptions)


class LipidRepresentative(LipidActivate):
    database_id: str
    feature_id: str = ""


class LipidExport(LipidCharts):
    preview: Literal["random", "strongest", "first"] | None = None
    sorting: LipidSorting = Field(default_factory=LipidSorting)
    filters: LipidFilters = Field(default_factory=LipidFilters)
    kind: Literal[
        "matrix",
        "candidates",
        "isotopes",
        "rules",
        "charts",
        "pie",
        "feature_nodes",
        "feature_edges",
        "molecule_nodes",
        "molecule_edges",
        "network_evidence",
    ] = "matrix"
