"""Lipid MS1 annotation, natural isotope review and filtered downloads."""

from fastapi import APIRouter
from fastapi.responses import Response

from .. import lipid_schemas as s
from ..schemas import RevisionRequest
from .projects import Identity, Service

router = APIRouter(prefix="/api/v1/workspace/lipids", tags=["lipids"])


@router.get("")
def info(manager: Service, identity: Identity, source: str = ""):
    return manager.lipid_info(identity, source)


@router.post("/database")
def database(body: RevisionRequest, manager: Service, identity: Identity):
    return manager.lipid_prepare(identity, body.revision)


@router.post("/run")
def run(body: s.LipidRun, manager: Service, identity: Identity):
    return manager.lipid_run(
        identity, body.revision, body.options.model_dump(), body.rules, body.label, body.source
    )


@router.post("/rules/import")
def import_rules(body: s.LipidRulesImport, manager: Service, identity: Identity):
    return manager.lipid_import_rules(identity, body.revision, body.content, body.format)


@router.post("/rules/apply")
def apply_rules(body: s.LipidRulesApply, manager: Service, identity: Identity):
    return manager.lipid_apply_rules(identity, body.revision, body.version, body.rules, body.source)


@router.post("/presets")
def preset(body: s.LipidPreset, manager: Service, identity: Identity):
    return manager.lipid_preset(identity, body.revision, body.name, body.rules)


@router.post("/activate")
def activate(body: s.LipidActivate, manager: Service, identity: Identity):
    return manager.lipid_activate(identity, body.revision, body.version, body.source)


@router.post("/review")
def review(body: s.LipidReview, manager: Service, identity: Identity):
    return manager.lipid_review(identity, body.revision, body.model_dump())


@router.post("/spectrum")
def annotation_spectrum(body: s.LipidSpectrum, manager: Service, identity: Identity):
    return manager.lipid_spectrum(
        identity, body.revision, body.version, body.feature_id, body.sample, body.source
    )


@router.post("/spectrum/axis")
def spectrum_axis(body: s.LipidSpectrumAxis, manager: Service, identity: Identity):
    return manager.lipid_spectrum_axis(identity, **body.model_dump())


@router.post("/spectrum/cells")
def feature_cells(body: s.FeatureCells, manager: Service, identity: Identity):
    from scMM.application.feature_cells import feature_cells as read_feature_cells

    return read_feature_cells(manager, identity, **body.model_dump())


@router.post("/spectrum/overlay")
def spectrum_overlay(body: s.LipidSpectrumOverlay, manager: Service, identity: Identity):
    return manager.lipid_spectrum_overlay(
        identity,
        body.revision,
        source=body.source,
        sample=body.sample,
        version_id=body.version,
        grouping=body.grouping,
    )


@router.post("/spectrum/profile-review")
def profile_review(body: s.LipidProfileReview, manager: Service, identity: Identity):
    return manager.annotation_profile_review(
        identity, body.revision, **body.model_dump(exclude={"revision"})
    )


@router.post("/isotope-spectrum")
def spectrum(body: s.IsotopeSpectrum, manager: Service, identity: Identity):
    from scMM.application.annotation_sources import feature_source
    from scMM.application.web_lipids import (
        catalog_relations,
        live_relation_reviews,
        selected_version,
    )
    from scMM.application.web_support import figure_view
    from scMM.plot.isotopes import isotope_spectrum

    with manager.access(identity) as workspace:
        workspace.check(body.revision)
        project = workspace.require_project()
        data, source_identity = feature_source(project, body.source)
        _, version = selected_version(project, data, body.version, body.source)
        version, _ = live_relation_reviews(version, catalog_relations(project, data, body.source))
        figure = isotope_spectrum(data, version, body.relation_id)
        metadata = dict(figure.layout.meta or {})
        metadata.update(
            lipid_version=version["id"],
            lipid_review_revision=version.get("review_revision", 0),
            annotation_source=body.source,
            annotation_source_identity=source_identity,
        )
        if body.source in {"", "current"}:
            metadata["dataset_token"] = list(project.workspace.token)
        figure.update_layout(meta=metadata)
        return {
            "workspace": manager.view(workspace),
            "value": figure_view(figure),
        }


@router.post("/query")
def query(body: s.LipidQuery, manager: Service, identity: Identity):
    return manager.lipid_query(identity, body.revision, body.model_dump())


@router.post("/charts")
def charts(body: s.LipidCharts, manager: Service, identity: Identity):
    return manager.lipid_charts(
        identity,
        body.revision,
        body.version,
        body.filters.model_dump(),
        body.view.model_dump(),
        body.source,
    )


@router.post("/charts/save")
def save_charts(body: s.LipidCharts, manager: Service, identity: Identity):
    return manager.lipid_chart_view(
        identity,
        body.revision,
        body.version,
        body.filters.model_dump(),
        body.view.model_dump(),
        body.source,
    )


@router.post("/representative")
def representative(body: s.LipidRepresentative, manager: Service, identity: Identity):
    return manager.lipid_representative(
        identity, body.revision, body.version, body.database_id, body.feature_id, body.source
    )


@router.post("/export")
def export(body: s.LipidExport, manager: Service, identity: Identity):
    content, media = manager.lipid_export(
        identity,
        body.revision,
        body.version,
        body.filters.model_dump(),
        body.kind,
        body.view.model_dump(),
        body.sorting.model_dump(),
        body.source,
        preview=body.preview,
    )
    extension = "json" if body.kind in {"rules", "charts"} else "csv"
    return Response(
        content,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="lipid-{body.kind}.{extension}"'},
    )


@router.post("/prm")
def prm(body: s.PrmExport, manager: Service, identity: Identity):
    import pandas as pd

    from scMM.application.annotation_sources import feature_source
    from scMM.application.web_lipids import selected_version
    from scMM.file.prm import PRMSettings, export_prm
    from scMM.util.lipid_annotation import filtered_candidates

    with manager.access(identity) as workspace:
        workspace.check(body.revision)
        project = workspace.require_project()
        data, _ = feature_source(project, body.source)
        _, version = selected_version(project, data, body.version, body.source)
        names = {}
        for row in filtered_candidates(version, {"candidates": "top"}):
            if row.get("name"):
                names.setdefault(row["feature_id"], set()).add(row["name"])
        names = {fid: " / ".join(sorted(labels)) for fid, labels in names.items()}
        for row in version["candidates"]:
            if row["feature_id"] not in version["selected"] and row.get("name"):
                names.setdefault(row["feature_id"], row["name"])
        for fid, label in version.get("annotation_names", {}).items():
            if label:
                names[fid] = label
        from scMM.util.lipid_annotation import feature_axis

        keys = [row.feature_id for row in body.targets]
        if len(set(keys)) != len(keys) or not set(keys) <= set(data.var_names):
            raise ValueError("请选择当前注释版本中不同且有实测 m/z 的特征。")
        try:
            _, mz = feature_axis(data)
            feature_mz = pd.Series(mz, index=data.var_names)
        except ValueError as exc:
            raise ValueError("请选择当前注释版本中不同且有实测 m/z 的特征。") from exc
        targets = pd.DataFrame(
            [
                {
                    **row.model_dump(),
                    "mz": float(feature_mz.at[row.feature_id]),
                    "name": names.get(row.feature_id, ""),
                }
                for row in body.targets
            ]
        )
        targets[["mz", "start", "stop"]] = targets[["mz", "start", "stop"]].apply(
            pd.to_numeric, errors="coerce"
        )
        settings = body.settings.model_dump()
        settings["hcd"] = tuple(settings["hcd"])
        payload = export_prm(PRMSettings(**settings), targets)
    return Response(
        payload,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="scmm-prm.zip"'},
    )


@router.get("/compare")
def compare(
    manager: Service,
    identity: Identity,
    revision: int,
    source: str,
    before: str,
    after: str,
    offset: int = 0,
):
    from scMM.application.annotation_sources import feature_source
    from scMM.application.web_lipids import selected_version, version_changes

    if not before or not after or before == after or offset < 0:
        raise ValueError("请选择两个不同的有效版本。")
    with manager.access(identity) as workspace:
        workspace.check(revision)
        project = workspace.require_project()
        data, _ = feature_source(project, source)
        versions = [selected_version(project, data, key, source)[1] for key in (before, after)]
        rows = version_changes(*versions)
        return {"total": len(rows), "rows": rows[offset : offset + 50]}
