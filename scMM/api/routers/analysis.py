"""Analysis and publication-export boundaries."""
# ruff: noqa: RUF001

from typing import Literal

from fastapi import APIRouter, Query, Request, Response

from .. import workflow_schemas as s
from .projects import Identity, Service

router = APIRouter(prefix="/api/v1", tags=["analysis"])


@router.post("/workspace/analysis/cell-spectra")
def spectra(body: s.CellSpectra, manager: Service, identity: Identity):
    from scMM.application.cell_spectra import cell_spectra

    return cell_spectra(manager, identity, **body.model_dump())


def _check_figure_identity(metadata, manager, identity):
    if not isinstance(metadata, dict):
        raise ValueError("图的来源身份格式无效。")
    if metadata.get("result_identity_valid") is False:
        raise ValueError("图的计算结果身份不明或已失效，请重新绘图。")
    parameters = metadata.get("parameters")
    candidate_figure = metadata.get("candidate_annotation_version") or (
        isinstance(parameters, dict) and parameters.get("entity") == "candidate"
    )
    if not candidate_figure and not any(
        metadata.get(key)
        for key in (
            "dataset_token",
            "result_name",
            "sample_id",
            "time_result_key",
            "lipid_version",
            "annotation_source_identity",
            "method_result",
            "batch_spectrum",
        )
    ):
        return
    with manager.access(identity) as workspace:
        project = workspace.require_project()
        if candidate_figure:
            from scMM.util.lipid_annotation import check_candidate_figure

            check_candidate_figure(project.workspace.require_data(), metadata)
        if metadata.get("batch_spectrum"):
            from scMM.application.extraction_spectra import batch_profile
            from scMM.application.project_batch import read_batch

            source = metadata["batch_spectrum"]
            if not isinstance(source, dict) or not isinstance(source.get("sha256"), str):
                raise ValueError("批次谱图的来源身份格式无效。")
            path = manager.batch_path(project, source.get("path"))
            batch_profile(path, read_batch(path), source.get("sample"), verify=source["sha256"])
        if metadata.get("method_result"):
            from scMM.application.method_reports import current_reports

            reports = current_reports(project.workspace.require_data())
            key = metadata["method_result"]
            report = reports.get(key) if isinstance(key, str) else None
            if not report or metadata.get("method_result_identity") != report["identity"]:
                raise ValueError("方法结果已失效，请重新读取后导出。")
        source = metadata.get("annotation_source", "")
        if metadata.get("annotation_source_identity") or metadata.get("lipid_version"):
            from scMM.application.annotation_sources import feature_source

            data, source_identity = feature_source(project, source)
            if metadata.get("annotation_source_identity", source_identity) != source_identity:
                raise ValueError("谱图来源已改变，请重新读取后导出。")
            if metadata.get("annotation_grouping_version") and metadata.get(
                "annotation_catalog_revision"
            ) != (project.ion_state or {}).get("revision"):
                raise ValueError("归组审核已改变，请重新读取后导出。")
        if metadata.get("lipid_version"):
            from scMM.application.web_lipids import selected_version

            _, version = selected_version(project, data, metadata["lipid_version"], source)
            if metadata.get("lipid_review_revision") != version.get("review_revision", 0):
                raise ValueError("注释审核已改变，请重新读取谱图后导出。")
        if metadata.get("time_result_key"):
            from scMM.util.time_results import valid_time_figure

            if not valid_time_figure(project.workspace.require_data(), metadata):
                raise ValueError("时间结果或作图输入已过期，请重新计算/绘图")
        if metadata.get("result_name"):
            if not isinstance(metadata["result_name"], str):
                raise ValueError("图的计算结果身份格式无效。")
            from scMM.application.result_catalog import project_result_identities

            expected = project_result_identities(project).get(metadata["result_name"])
            if not expected or expected != metadata.get("result_identity"):
                raise ValueError("图的计算结果已改变，请重新绘图。")
        if (
            metadata.get("dataset_token")
            and list(project.workspace.token) != metadata["dataset_token"]
        ):
            raise ValueError("图形已过期，请基于当前数据重新绘图。")
        if metadata.get("sample_id"):
            from scMM.application.preview_cache import file_identity

            sample = manager.sample(project, metadata["sample_id"])
            path = manager.storage.resolve_raw_file(sample["storage"], sample["path"])
            if not isinstance(metadata.get("input_identity"), dict):
                raise ValueError("原始图的输入身份格式无效，请重新读取。")
            expected = {key: str(value) for key, value in file_identity(path).items()}
            supplied = {key: str(value) for key, value in metadata["input_identity"].items()}
            if expected != supplied:
                raise ValueError("原始文件已改变，请重新读取后下载。")


@router.post("/workspace/figures/check", status_code=204)
def figure_check(body: s.FigureIdentity, request: Request, manager: Service):
    _check_figure_identity(body.metadata, manager, request.headers.get("x-scmm-workspace", ""))
    return Response(status_code=204)


@router.post("/workspace/figures/data")
def figure_data(body: s.FigureData, manager: Service, identity: Identity):
    manager.current(identity)
    _check_figure_identity(
        body.figure.get("layout", {}).get("meta") or {},
        manager,
        identity,
    )
    from scMM.plot.export import data_archive

    return Response(data_archive(body.figure), media_type="application/zip")


@router.post("/workspace/figures/pdf")
def figure_pdf(body: s.FigurePDF, manager: Service, identity: Identity):
    manager.current(identity)
    _check_figure_identity(body.identity, manager, identity)
    from scMM.plot.export import publication_pdf

    return Response(
        publication_pdf(body.svg, body.width_mm, body.height_mm, font_family=body.font_family),
        media_type="application/pdf",
    )


@router.get("/workspace/analysis")
def analysis(manager: Service, identity: Identity, compact: bool = True):
    return manager.analysis_info(identity, compact=compact)


@router.get("/workspace/analysis/values")
def observation_values(
    manager: Service,
    identity: Identity,
    column: str,
    revision: int,
    query: str = "",
    offset: int = Query(default=0, ge=0),
):
    with manager.access(identity) as workspace:
        workspace.check(revision)
        obs = workspace.require_project().workspace.require_data().obs
        if column not in obs:
            raise ValueError("所选字段不存在，请刷新。")
        rows = sorted(
            v for v in obs[column].dropna().astype(str).unique() if query.casefold() in v.casefold()
        )
        return {"total": len(rows), "rows": rows[offset : offset + 200]}


@router.get("/workspace/analysis/annotated-features")
def annotated_features(manager: Service, identity: Identity):
    from scMM.application.annotation_sources import analysis_annotations

    with manager.access(identity) as workspace:
        project = workspace.require_project()
        names, version = analysis_annotations(project, project.workspace.require_data())
        if version is None:
            raise ValueError("请先为当前统计输入的测量来源激活有效注释。")
        return {"features": list(names), "source": "active_annotation_candidates", "summed": False}


@router.get("/workspace/analysis/feature-review-target")
def feature_review_target(manager: Service, identity: Identity, feature: str):
    from scMM.application.annotation_sources import analysis_review_source

    with manager.access(identity) as workspace:
        project = workspace.require_project()
        source, mapping = analysis_review_source(project, project.workspace.require_data())
        if feature not in mapping:
            raise ValueError("所选变量没有可回看的实测峰。")
        return {"source": source, "feature": mapping[feature]}


@router.get("/workspace/analysis/marker-features")
def marker_features(manager: Service, identity: Identity, group: str | None = None):
    with manager.access(identity) as workspace:
        value = manager.result_value(workspace.require_project(), "markers")
        table = value["table"]
        if value.get("method") != "classifier" or not {"group", "weight", "rank"} <= set(table):
            raise ValueError("请先运行分类 Marker，再按组选择正权重特征。")
        groups = table["group"].astype(str).drop_duplicates().tolist()
        if group is None:
            return {"groups": groups, "features": []}
        if group not in groups:
            raise ValueError("所选分组不在当前分类 Marker 结果中。")
        selected = table[(table["group"].astype(str) == group) & (table["weight"] > 0)]
        features = selected.sort_values("rank")["feature_id"].drop_duplicates().head(50).tolist()
        return {"groups": groups, "features": features}


@router.get("/workspace/analysis/features")
def features(
    manager: Service,
    identity: Identity,
    query: str = Query(default="", max_length=1000),
    sort: Literal["mean", "total", "median", "detection", "mz", "name"] = "mean",
    descending: bool = True,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=200, ge=1, le=1000),
):
    return manager.feature_choices(
        identity, query=query, sort=sort, descending=descending, offset=offset, limit=limit
    )


@router.get("/workspace/analysis/qc")
def qc(manager: Service, identity: Identity):
    return manager.qc_view(identity)


@router.post("/workspace/analysis/qc-plot")
def qc_plot(body: s.QCPlot, manager: Service, identity: Identity):
    return manager.qc_plot(identity, **body.model_dump())


@router.get("/workspace/analysis/figures/{key}")
def saved_figure(key: str, manager: Service, identity: Identity):
    return manager.saved_figure(identity, key)


@router.post("/workspace/analysis/operation")
def operation(body: s.Operation, manager: Service, identity: Identity):
    options = s.options_for(s.OPERATIONS[body.operation], body.options)
    return manager.run_operation(
        identity, body.revision, body.operation, options, preview=body.preview
    )


@router.post("/workspace/analysis/invalidate")
def invalidate(body: s.Invalidate, manager: Service, identity: Identity):
    return manager.invalidate_results(identity, body.revision, body.names)


@router.get("/workspace/analysis/results/{name}")
def result(
    name: Literal["differential", "markers", "network", "supervised", "shap"],
    manager: Service,
    identity: Identity,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=200, ge=1, le=1000),
    row_filter: Literal[
        "all", "finite_effect", "single_zero", "both_zero", "not_estimable"
    ] = "all",
):
    return manager.result_view(identity, name, offset, limit, row_filter=row_filter)


@router.post("/workspace/analysis/plot")
def plot(body: s.Plot, manager: Service, identity: Identity):
    options = s.options_for(s.PLOTS.get(body.kind, s.Controls), body.options)
    return manager.analysis_plot(identity, body.revision, body.kind, options)


@router.get("/workspace/analysis/time")
def time_info(
    manager: Service,
    identity: Identity,
    query: str = Query(default="", max_length=256),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=200, ge=1, le=1000),
):
    return manager.time_info(identity, query=query, offset=offset, limit=limit)


@router.post("/workspace/analysis/time")
def time_operation(body: s.TimeOperation, manager: Service, identity: Identity):
    options = s.options_for(
        {
            "palantir": s.TimePalantir,
            "trajectory": s.TimeTrajectory,
            "velocity": s.TimeVelocity,
            "trends": s.TimeTrends,
            "trend_clusters": s.TimeTrendClusters,
        }[body.operation],
        body.options,
    )
    return manager.run_time(identity, body.revision, body.operation, options)


@router.get("/workspace/analysis/time/download")
def time_download(manager: Service, identity: Identity, key: str):
    return Response(
        manager.time_download(identity, key),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="scmm-time-result.zip"'},
    )


@router.get("/workspace/analysis/time/result")
def time_result(manager: Service, identity: Identity, key: str):
    return manager.time_result(identity, key)


@router.put("/workspace/analysis/settings")
def settings(body: s.ViewSettings, manager: Service, identity: Identity):
    return manager.save_view_settings(identity, body.revision, body.analysis, body.legend)


@router.post("/workspace/analysis/selection-labels")
def selection_labels(body: s.SelectionLabel, manager: Service, identity: Identity):
    from scMM.application.selection_labels import update
    from scMM.application.web_projects import project_candidate

    with manager.access(identity, operation="selection_labels") as workspace:
        workspace.check(body.revision)
        candidate = project_candidate(workspace.require_project())
        update(candidate.workspace, **body.model_dump(exclude={"revision"}))
        candidate.saved_reports = {}
        candidate.views.pop("figures", None)
        candidate.dirty = True
        candidate.report_token = candidate.workspace.token
        workspace.project = candidate
        workspace.revision += 1
        return manager.view(workspace)


@router.get("/workspace/analysis/selection-labels")
def selection_info(manager: Service, identity: Identity):
    import json

    from scMM.application.selection_labels import source

    with manager.access(identity) as workspace:
        state = workspace.require_project().workspace
        data = source(state)
        return {
            "labels": json.loads(data.uns.get("scmm_selection_json", "{}")),
            "cells": data.n_obs,
            "features": data.n_vars,
        }


@router.post("/workspace/analysis/annotations/{action}")
def annotation_table(
    action: Literal["preview", "apply"],
    body: s.AnnotationTable,
    manager: Service,
    identity: Identity,
):
    from scMM.application.annotation_tables import apply_annotation_table

    return apply_annotation_table(manager, identity, action, body.model_dump())


@router.post("/workspace/analysis/msms")
def msms(body: s.MSMSSearch, manager: Service, identity: Identity):
    return manager.annotation_msms(
        identity,
        body.revision,
        source=body.source,
        options=body.model_dump(exclude={"revision", "source"}),
    )


@router.get("/workspace/analysis/annotation-evidence")
def annotation_evidence(manager: Service, identity: Identity, source: str = "", feature: str = ""):
    return manager.annotation_evidence_list(identity, source=source, feature=feature)


@router.get("/workspace/analysis/annotation-evidence/record")
def annotation_evidence_record(manager: Service, identity: Identity, key: str):
    return manager.annotation_evidence_record(identity, key)


@router.post("/workspace/analysis/annotation-evidence/import")
def import_evidence(body: s.AnnotationEvidenceImport, manager: Service, identity: Identity):
    return manager.annotation_import_evidence(identity, **body.model_dump())


@router.post("/workspace/analysis/annotation-evidence/{action}")
def link_evidence(
    action: Literal["preview", "apply"],
    body: s.AnnotationEvidenceLink,
    manager: Service,
    identity: Identity,
):
    return manager.annotation_link(identity, preview=action == "preview", **body.model_dump())


@router.get("/workspace/analysis/selection-axes")
def selection_axes(
    manager: Service,
    identity: Identity,
    query: str = Query(default="", max_length=1000),
    pool: bool = True,
    embeddings: bool = True,
):
    from scMM.application.selection_labels import axis_choices

    with manager.access(identity) as workspace:
        return axis_choices(
            workspace.require_project().workspace, query, pool=pool, embeddings=embeddings
        )


@router.post("/workspace/analysis/selection-plot")
def selection_plot(body: s.SelectionPlot, manager: Service, identity: Identity):
    from scMM.application.selection_labels import selection_figure
    from scMM.application.web_support import figure_view

    with manager.access(identity) as workspace:
        workspace.check(body.revision)
        state = workspace.require_project().workspace
        figure = selection_figure(state, **body.model_dump(exclude={"revision"}))
        return {"workspace": manager.view(workspace), "value": figure_view(figure)}


@router.get("/workspace/analysis/data-inspection")
def data_inspection(
    manager: Service,
    identity: Identity,
    feature_offset: int = Query(default=0, ge=0),
    feature_query: str = Query(default="", max_length=200),
    name_filter: Literal["all", "named", "unnamed"] = "all",
):
    from scMM.application.data_inspection import inspect_data

    with manager.access(identity) as workspace:
        return inspect_data(
            workspace.require_project().workspace.require_features(),
            feature_offset,
            feature_query,
            name_filter,
        )


@router.get("/workspace/analysis/workflow-status")
def workflow_status(manager: Service, identity: Identity):
    from scMM.application.data_inspection import workflow_status as status

    with manager.access(identity) as workspace:
        return status(workspace.require_project())
