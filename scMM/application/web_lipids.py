"""Transactional annotation versions, review, presets and precision CSV exports."""
# ruff: noqa: RUF001

import json
from copy import deepcopy
from datetime import UTC, datetime
from importlib.resources import files
from uuid import uuid4

import numpy as np
import pandas as pd

from scMM.util.lipid_annotation import (
    STORAGE_KEY,
    annotate_lipids,
    feature_only,
    feature_samples,
    filtered_candidates,
    filtered_feature_ids,
    isotope_feature_ids,
    version_valid,
)
from scMM.util.lipid_isotopes import ADDUCTS
from scMM.util.lipid_names import lipid_display_fields, record_species
from scMM.util.lipid_network import apply_support, intensity_layers
from scMM.util.lipid_network_views import annotation_charts, representatives
from scMM.util.lipid_rules import import_rules, rank_candidates, validate_rules
from scMM.util.lipid_spectrum import (
    annotation_spectrum,
    apply_review,
    inherit_reviews,
    measured_spectrum,
    spectrum_overlay,
)

from .annotation_sources import feature_source, source_versions
from .identity import actor
from .lipid_database import database_status, load_database, load_databases, prepare_database
from .preferences import preferences_path
from .projects import project_lock, write_json
from .web_support import table_view


def rules_presets():
    path = preferences_path().with_name("lipid-rules.json")
    presets = {}
    for resource in sorted(
        files("scMM").joinpath("resources/lipid_rules").iterdir(), key=lambda r: r.name
    ):
        if resource.name.endswith(".json"):
            rules = validate_rules(json.loads(resource.read_text(encoding="utf-8")), ADDUCTS)
            presets[rules["name"]] = rules
    # Existing named user presets keep their saved values, including older drafts.
    if path.is_file():
        presets.update(json.loads(path.read_text(encoding="utf-8")))
    return presets


def save_rules_preset(name, rules):
    name = name.strip()
    if not name:
        raise ValueError("请输入预设名称。")
    rules = validate_rules(rules, ADDUCTS)
    path = preferences_path().with_name("lipid-rules.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    with project_lock(path.parent):
        presets = rules_presets()
        if name in presets:
            raise ValueError("预设名称已存在，请使用新名称。")
        custom = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        custom[name] = {**rules, "name": name}
        write_json(path, custom)
    return rules_presets()


def selected_version(project, data, identity, source=""):
    store = source_versions(project, data, source)
    version = next((v for v in store["versions"] if v["id"] == (identity or store["active"])), None)
    if version is None:
        raise ValueError("请先运行注释并选择有效版本。")
    if not version_valid(data, version):
        raise ValueError("注释版本的特征、细胞、样本分组或强度来源已改变，请重新运行。")
    return store, version


def persist_annotation(data, store):
    data.uns[STORAGE_KEY] = json.dumps(store, ensure_ascii=False, allow_nan=False)
    active = next((v for v in store["versions"] if v["id"] == store["active"]), None)
    for column in ("lipid_candidate_ids", "lipid_isotope_match", "lipid_annotation_version"):
        if column in data.var:
            del data.var[column]
    if active:
        grouped = {}
        for row in active["candidates"]:
            grouped.setdefault(row["feature_id"], []).append(row["candidate_id"])
        isotopes = isotope_feature_ids(active)
        data.var["lipid_candidate_ids"] = [
            json.dumps(grouped.get(str(f), [])) for f in data.var_names
        ]
        data.var["lipid_isotope_match"] = [str(f) in isotopes for f in data.var_names]
        data.var["lipid_annotation_version"] = active["id"]


def persist_source_annotation(project, data, source, store):
    if source in {"", "current"}:
        persist_annotation(data, store)
        return
    state = project.ion_state
    state["registry"].setdefault("feature_annotations", {})[source] = {
        "root_identity": state["roots"][source]["metadata"]["identity"],
        "store": store,
    }
    state["revision"] += 1


def relation_labels(project, rows):
    names = {sample["id"]: sample["name"] for sample in project.samples}
    return [{**row, "sample_name": names.get(row["sample"], row["sample"])} for row in rows]


def catalog_relations(project, data, source="", grouping=""):
    """Snapshot reviewed root relations without changing the ion registry or its matrices."""
    state = project.ion_state
    if state is None:
        return []
    if source in {"", "current"}:
        branch = state["branches"].get(state["active_branch_id"])
        if branch is None:
            return []
        view = state["views"][branch["view_id"]]
        if view["variable_kind"] != "feature":
            return []
    else:
        view = {"root_id": source}
    entries = [
        (key, entry)
        for key, entry in state["registry"]["grouping"].items()
        if entry["root_id"] == view["root_id"]
        and (
            key == grouping
            if grouping
            else not view.get("grouping_id") or key == view["grouping_id"]
        )
    ]
    if not entries:
        return []
    key, entry = entries[-1]
    ids = set(data.var_names)
    result = []
    for row in entry["grouping"]["relations"]:
        if not {row["left_feature_id"], row["right_feature_id"]} <= ids:
            continue
        result.append(
            {
                **deepcopy(row),
                "relation_id": f"catalog:{key}:{row['relation_id']}",
                "origin": "ion_catalog_snapshot",
                "catalog_relation_id": row["relation_id"],
                "grouping_version": key,
                "source": row["left_feature_id"],
                "target": row["right_feature_id"],
                "type": row["kind"],
                "candidate_ids": [],
                "review": entry.get("relation_reviews", {}).get(row["relation_id"], "pending"),
            }
        )
    return result


def relation_role(row, candidates):
    """Only explicit, directed chemical roles can share a review decision."""
    kind = row.get("type") or ("isotope" if "parent_feature_id" in row else "")
    left = row.get("source", row.get("parent_feature_id"))
    right = row.get("target", row.get("isotope_feature_id"))
    if kind == "isotope":
        species = row.get("left_species") or row.get("adduct")
        order = row.get("order")
        charge = row.get("charge_magnitude", 1)
        if species and order and species == row.get("right_species", species):
            return kind, left, right, species, charge, order
    elif kind == "adduct":
        roles = []
        for feature, key in ((left, "left_species"), (right, "right_species")):
            species = {
                candidates[c]["adduct"]
                for c in row.get("candidate_ids", [])
                if c in candidates and candidates[c]["feature_id"] == feature
            }
            roles.append(row.get(key) or (next(iter(species)) if len(species) == 1 else ""))
        if all(roles):
            return kind, left, right, *roles
    return None


def live_relation_reviews(version, catalog):
    """Expose live decisions while retaining candidate-specific evidence and historical disagreements."""
    candidates = {r["candidate_id"]: r for r in version["candidates"]}
    by_role = {}
    for row in catalog:
        role = relation_role(row, candidates)
        if role is not None:
            by_role.setdefault(role, []).append(row)
    linked = {}
    conflicts = list(version.get("review_conflicts", []))
    for name in ("relations", "adduct_relations"):
        rows = []
        for row in version.get(name, []):
            matches = by_role.get(relation_role(row, candidates), [])
            if len(matches) == 1:
                current = matches[0]
                linked[row["relation_id"]] = current
                previous = row.get("review", "pending")
                if previous != "pending" and previous != current["review"]:
                    conflicts.append(
                        {
                            "relation": row["relation_id"],
                            "grouping_relation": current["relation_id"],
                            "recorded": previous,
                            "current": current["review"],
                        }
                    )
                row = {**row, "review": current["review"], "shared_review": current["relation_id"]}
            rows.append(row)
        if name in version:
            version = {**version, name: rows}
    return {**version, "catalog_relations": catalog, "review_conflicts": conflicts}, linked


class LipidWorkflow:
    def lipid_info(self, identity, source=""):
        with self.access(identity) as workspace:
            project = workspace.require_project()
            data, _ = feature_source(project, source)
            store = source_versions(project, data, source)
            registry = (project.ion_state or {}).get("registry", {})
            return {
                "database": database_status(),
                "quantitation_available": not feature_only(data),
                "feature_columns": list(dict.fromkeys(["mz", *map(str, data.var.columns)])),
                "adducts": ADDUCTS,
                "presets": rules_presets(),
                "active": store["active"],
                "layers": [] if feature_only(data) else intensity_layers(data)["raw"],
                "molecule_layers": intensity_layers(data)["molecule"],
                "sample_field": next(
                    (k for k in ("sample_id", "sample", "source_file") if k in data.obs), ""
                ),
                "samples": sorted(set(feature_samples(data).tolist())),
                "grouping_versions": [
                    key
                    for key, entry in registry.get("grouping", {}).items()
                    if entry["root_id"] == source
                ],
                "condition_fields": [
                    str(k)
                    for k in data.obs
                    if k not in {"sample_id", "sample", "source_file"}
                    and data.obs[k].nunique() <= 100
                ],
                "condition_values": {
                    str(k): sorted(data.obs[k].dropna().astype(str).unique().tolist())
                    for k in data.obs
                    if data.obs[k].nunique() <= 100
                },
                "default_layer": data.uns.get("scmm_workbench", {}).get("original_layer", ""),
                "resolution": project.manifest["parameters"].get("resolution"),
                "versions": [
                    {
                        "id": v["id"],
                        "label": v["label"],
                        "created_at": v["created_at"],
                        "valid": version_valid(data, v),
                        "mass_only": v.get("mass_only", False),
                        "polarity": v["parameters"].get("polarity"),
                        "candidates": len(v["candidates"]),
                        "isotope_matches": sum(r["matched"] for r in v["relations"]),
                    }
                    for v in store["versions"]
                ],
            }

    def lipid_prepare(self, identity, revision):
        with self.access(identity) as workspace:
            workspace.check(revision)
            workspace.require_project()
            result = prepare_database()
            return {"workspace": self.view(workspace), "value": result}

    def lipid_run(self, identity, revision, options, rules, label, source=""):
        from .web_projects import project_candidate

        with self.access(identity, operation="lipid_annotation") as workspace:
            workspace.check(revision)
            project = workspace.require_project()
            rules = validate_rules(rules, ADDUCTS)
            if len(set(options["adducts"])) != len(options["adducts"]) or any(
                a not in ADDUCTS for a in options["adducts"]
            ):
                raise ValueError("请选择有效且不重复的单电荷加合物。")
            polarity = options["polarity"]
            modes = {ADDUCTS[name]["polarity"] for name in options["adducts"]}
            if polarity != "both":
                modes &= {polarity}
            if not modes:
                raise ValueError("请至少选择一种与当前模式匹配的加合物。")
            selected_databases = list(
                dict.fromkeys(
                    name for name in [options["database"], *options.get("databases", [])] if name
                )
            )
            if not selected_databases and not database_status()["available"]:
                prepare_database()
            if len(selected_databases) <= 1:
                database, database_identity = load_database(
                    selected_databases[0] if selected_databases else ""
                )
            else:
                database, database_identity = load_databases(selected_databases)
            from .lipid_database import check_database_polarity

            check_database_polarity(database_identity, modes)
            candidate = project_candidate(project)
            data, _ = feature_source(candidate, source)
            version = annotate_lipids(data, database, database_identity, options, rules)
            version["catalog_relations"] = catalog_relations(candidate, data, source)
            version.update(
                id=uuid4().hex,
                label=label.strip() or "注释与同位素",
                created_at=datetime.now(UTC).isoformat(),
            )
            store = source_versions(candidate, data, source)
            if store["active"]:
                previous = next((v for v in store["versions"] if v["id"] == store["active"]), None)
                if previous:
                    inherit_reviews(previous, version)
                    apply_support(version)
                    rank_candidates(version["candidates"], version["rules"])
            store["versions"].append(version)
            store["active"] = version["id"]
            persist_source_annotation(candidate, data, source, store)
            candidate.dirty = True
            workspace.project = candidate
            workspace.revision += 1
            return self.view(workspace)

    def lipid_import_rules(self, identity, revision, content, format):
        with self.access(identity) as workspace:
            workspace.check(revision)
            return import_rules(content, format, ADDUCTS)

    def lipid_preset(self, identity, revision, name, rules):
        with self.access(identity) as workspace:
            workspace.check(revision)
            return {"workspace": self.view(workspace), "value": save_rules_preset(name, rules)}

    def lipid_edit(self, identity, revision, version_id, action, source=""):
        from .web_projects import project_candidate

        with self.access(identity) as workspace:
            workspace.check(revision)
            candidate = project_candidate(workspace.require_project())
            data, _ = feature_source(candidate, source)
            store, version = selected_version(candidate, data, version_id, source)
            action(version, candidate)
            version["review_revision"] = version.get("review_revision", 0) + 1
            apply_support(version)
            rank_candidates(version["candidates"], version["rules"])
            persist_source_annotation(candidate, data, source, store)
            candidate.dirty = True
            workspace.project = candidate
            workspace.revision += 1
            return self.view(workspace)

    def lipid_apply_rules(self, identity, revision, version_id, rules, source=""):
        rules = validate_rules(rules, ADDUCTS)

        def action(version, _candidate):
            version["rules"] = rules
            rank_candidates(version["candidates"], rules)

        return self.lipid_edit(identity, revision, version_id, action, source)

    def lipid_review(self, identity, revision, values):
        source = values.get("source", "")
        relation_id = values.get("relation_id")
        requested = list(dict.fromkeys(values.get("relation_ids") or ()))
        if relation_id and requested:
            raise ValueError("请选择单条关系或一组关系审核。")
        if relation_id:
            requested = [relation_id]

        def ion_options(row):
            return {
                "kind": "relation",
                "version": row["grouping_version"],
                "target_id": row["catalog_relation_id"],
                "decision": values["review"],
                "scope": {"root_id": source},
                "reason": "从测量峰工作台人工核对关系",
            }

        def action(version, candidate):
            data, _ = feature_source(candidate, source)
            local = {
                r["relation_id"]
                for key in ("relations", "adduct_relations")
                for r in version.get(key, [])
            }
            catalog = catalog_relations(candidate, data, source, values.get("grouping", ""))
            by_id = {row["relation_id"]: row for row in catalog}
            _, linked = live_relation_reviews(version, catalog)
            by_id.update(linked)
            if not set(requested) <= (local | by_id.keys()):
                raise ValueError("所选关系不属于当前注释与测量来源。")
            principal = actor.get()
            explicit = [key for key in requested if key in local]
            if explicit or values.get("feature_id") is not None or not requested:
                apply_review(
                    version,
                    {
                        **values,
                        "relation_id": relation_id if relation_id in local else None,
                        "relation_ids": explicit,
                    },
                    set(data.var_names),
                    reviewer=principal["id"] if principal else "local-api",
                    timestamp=datetime.now(UTC).isoformat(),
                )
            shared = {
                (row["grouping_version"], row["catalog_relation_id"]): row
                for key in requested
                if (row := by_id.get(key)) is not None
            }
            for row in shared.values():
                self.apply_ion_review(candidate, **ion_options(row))

        if relation_id and not values["version"]:
            with self.access(identity) as workspace:
                workspace.check(revision)
                project = workspace.require_project()
                data, _ = feature_source(project, source)
                catalog = catalog_relations(project, data, source, values.get("grouping", ""))
                row = next((row for row in catalog if row["relation_id"] == relation_id), None)
                if row is not None:
                    self.ion_review(identity, revision, **ion_options(row))
                    return self.view(workspace)
        return self.lipid_edit(identity, revision, values["version"], action, source)

    def lipid_spectrum(self, identity, revision, version_id, feature_id="", sample="", source=""):
        with self.access(identity) as workspace:
            workspace.check(revision)
            project = workspace.require_project()
            data, _ = feature_source(project, source)
            _, version = selected_version(project, data, version_id, source)
            value = annotation_spectrum(data, version, feature_id=feature_id, sample=sample)
            value["dataset_token"] = list(project.workspace.token)
            return {"workspace": self.view(workspace), "value": value}

    def lipid_spectrum_axis(self, identity, revision, *, source, sample, profile=False):
        with self.access(identity) as workspace:
            workspace.check(revision)
            project = workspace.require_project()
            data, source_identity = feature_source(project, source)
            raw_layers = [] if feature_only(data) else intensity_layers(data)["raw"]
            original = data.uns.get("scmm_workbench", {}).get("original_layer")
            layer = original if original in raw_layers else "X"
            axis = measured_spectrum(data, sample=sample, layer=layer)
            if profile:
                import pandas as pd

                from scMM.plot.raw import _peak_preserving_downsample

                from .extraction_spectra import annotation_profile

                try:
                    measured = annotation_profile(self, project, data, sample=sample)
                except (OSError, ValueError, KeyError) as exc:
                    axis["profile_note"] = str(exc)
                    measured = None
                if measured is not None and not len(measured[0]):
                    axis["profile_note"] = "实测叠加谱为空。"
                    measured = None
                if measured is not None:
                    mz, intensity, _, contributors, digest = measured
                    display = _peak_preserving_downsample(
                        pd.DataFrame({"mz": mz, "intensity": intensity}), 30_000, "intensity"
                    )
                    axis.update(
                        spectrum_kind="measured_profile",
                        intensity_label="Summed intensity",
                        relative_intensity_allowed=True,
                        profile={
                            "x": display.mz.tolist(),
                            "y": display.intensity.tolist(),
                            "base_peak": float(np.max(intensity)),
                            "digest": digest,
                        },
                    )
                    axis["intensity_source"].update(
                        layer="", kind="summed_profile", contributors=contributors
                    )
                    for peak in axis["peaks"]:
                        peak["intensity"] = (
                            float(np.interp(peak["mz"], mz, intensity))
                            if mz[0] <= peak["mz"] <= mz[-1]
                            else None
                        )
            return {**axis, "source": source, "source_identity": source_identity}

    def lipid_spectrum_overlay(
        self, identity, revision, *, source, sample, version_id, grouping=""
    ):
        with self.access(identity) as workspace:
            workspace.check(revision)
            project = workspace.require_project()
            data, source_identity = feature_source(project, source)
            catalog = catalog_relations(project, data, source, grouping)
            if version_id:
                _, version = selected_version(project, data, version_id, source)
                display, _ = live_relation_reviews(version, catalog)
                overlay = spectrum_overlay(display, data.var_names, sample=sample)
            else:
                overlay = {
                    "peaks": [],
                    "version": "",
                    "review_revision": 0,
                    "review_conflicts": [],
                    "relations": [{**r, "id": r["relation_id"]} for r in catalog],
                }
            from .annotation_evidence import evidence_registry

            external = evidence_registry(project).get("feature_fields", {}).get(source, {})
            display_name = external.get("display_name", external.get("manual_annotation", {}))
            if source in {"", "current"}:
                column = next(
                    (key for key in ("display_name", "manual_annotation") if key in data.var), None
                )
                if column:
                    display_name = data.var[column].fillna("").astype(str).to_dict()
            return {
                **overlay,
                "source_identity": source_identity,
                "sample": sample,
                "external_names": {k: v for k, v in display_name.items() if v},
                "grouping": catalog[0]["grouping_version"] if catalog else grouping,
                "catalog_revision": (project.ion_state or {}).get("revision"),
            }

    def lipid_activate(self, identity, revision, version_id, source=""):
        from .web_projects import project_candidate

        with self.access(identity) as workspace:
            workspace.check(revision)
            candidate = project_candidate(workspace.require_project())
            data, _ = feature_source(candidate, source)
            store = source_versions(candidate, data, source)
            if version_id:
                selected_version(candidate, data, version_id, source)
            store["active"] = version_id
            persist_source_annotation(candidate, data, source, store)
            candidate.dirty = True
            workspace.project = candidate
            workspace.revision += 1
            return self.view(workspace)

    def lipid_query(self, identity, revision, values):
        with self.access(identity) as workspace:
            workspace.check(revision)
            project = workspace.require_project()
            source = values.get("source", "")
            data, _ = feature_source(project, source)
            _, version = selected_version(project, data, values["version"], source)
            version, _ = live_relation_reviews(version, catalog_relations(project, data, source))
            filters = values["filters"]
            if filters["adduct_mode"] == "specified" and not filters["adducts"]:
                raise ValueError("请指定保留的加合物。")
            ids = filtered_feature_ids(data, version, filters)
            ids_set = set(ids)
            all_rows = filtered_candidates(version, filters)
            candidates = [
                {**r, **lipid_display_fields(r)}
                for r in all_rows
                if r["feature_id"] in ids_set
                and (not values["feature_id"] or r["feature_id"] == values["feature_id"])
            ]
            by_candidate_id = {r["candidate_id"]: r for r in version["candidates"]}
            relations = [
                {**r, **lipid_display_fields(by_candidate_id.get(r["parent_candidate_id"], r))}
                for r in version["relations"]
                if not values["feature_id"]
                or values["feature_id"] in {r["parent_feature_id"], r["isotope_feature_id"]}
            ]
            from .lipid_sorting import intensity_sort, sorted_rows

            sorting = values.get("sorting", {})
            if sorting.get("candidate_sort") == "intensity":
                candidates = intensity_sort(data, version, candidates)
            if sorting.get("relation_sort") == "intensity":
                relations = intensity_sort(data, version, relations, isotope=True)
            candidates = sorted_rows(
                candidates,
                sorting.get("candidate_sort", "recommended"),
                sorting.get("candidate_descending", False),
            )
            relations = relation_labels(project, relations)
            relations = sorted_rows(
                relations,
                sorting.get("relation_sort", "recommended"),
                sorting.get("relation_descending", False),
            )
            feature_mz = dict(
                zip(
                    data.var_names,
                    np.asarray(data.var.get("mz", data.var_names), dtype=float),
                    strict=True,
                )
            )
            matched = isotope_feature_ids(version)
            counts = pd.Series([r["feature_id"] for r in all_rows]).value_counts().to_dict()

            def _group_candidates(source_rows):
                buckets = {}
                for row in source_rows:
                    species_name = record_species(row)
                    enriched = {**row, **lipid_display_fields(row)}
                    key = (
                        row["feature_id"],
                        species_name,
                        row["formula"],
                        row["adduct"],
                        row.get("database_sha256") or row.get("database_filename", ""),
                    )
                    buckets.setdefault(key, []).append(enriched)
                result = []
                for key, group_rows in buckets.items():
                    rep = group_rows[0]
                    statuses = {r.get("ms2_status", "not_supplied") for r in group_rows}
                    ms2_summary = next(iter(statuses)) if len(statuses) == 1 else "mixed"
                    result.append(
                        {
                            "group_key": "|".join(key),
                            "label": key[1],
                            "chain_length": rep["chain_length"],
                            "feature_id": key[0],
                            "formula": key[2],
                            "adduct": key[3],
                            "query_mz": rep.get("query_mz"),
                            "theoretical_mz": rep.get("theoretical_mz"),
                            "ppm_error": rep.get("ppm_error"),
                            "abs_ppm_error": rep.get("abs_ppm_error"),
                            "ppm_band": rep.get("ppm_band"),
                            "CATEGORY": rep.get("CATEGORY", ""),
                            "MAIN_CLASS": rep.get("MAIN_CLASS", ""),
                            "SUB_CLASS": rep.get("SUB_CLASS", ""),
                            "database_filename": rep.get("database_filename", ""),
                            "ms2_status": ms2_summary,
                            "top_ranked": any(r.get("top_ranked") for r in group_rows),
                            "scored": any(r.get("scored") for r in group_rows),
                            "class_score": rep.get("class_score"),
                            "adduct_score": rep.get("adduct_score"),
                            "rule_score": rep.get("rule_score"),
                            "score_evidence": rep.get("score_evidence"),
                            "network_level": rep.get("network_level", 0),
                            "network_inconsistent": rep.get("network_inconsistent", False),
                            "network_samples": rep.get("network_samples", []),
                            "network_relations": rep.get("network_relations", []),
                            "candidate_ids": [r["candidate_id"] for r in group_rows],
                            "member_count": len(group_rows),
                            "rows": group_rows,
                        }
                    )
                return result

            all_groups = _group_candidates(candidates)
            candidate_groups = all_groups[values["offset"] : values["offset"] + values["limit"]]
            # Row table remains uncollapsed for downstream exports and compatibility.
            table = table_view(
                pd.DataFrame(candidates[values["offset"] : values["offset"] + values["limit"]]),
                limit=values["limit"],
            )
            table["total"] = len(candidates)
            for_review = candidates
            if values["feature_id"]:
                for_review = sorted_rows(
                    [
                        {**r, **lipid_display_fields(r)}
                        for r in version["candidates"]
                        if r["feature_id"] == values["feature_id"]
                    ],
                    sorting.get("candidate_sort", "recommended"),
                    sorting.get("candidate_descending", False),
                )
            feature_offset = int(values.get("feature_offset", 0))
            review_groups_all = _group_candidates(for_review)
            feature_candidate_groups = review_groups_all[
                feature_offset : feature_offset + values["limit"]
            ]
            review_rows = for_review[feature_offset : feature_offset + values["limit"]]
            review_table = table_view(
                pd.DataFrame([{**row, "species": record_species(row)} for row in review_rows]),
                limit=values["limit"],
            )
            review_table["total"] = len(for_review)
            isotope_groups = {}
            for row in relations:
                key = tuple(
                    row.get(key)
                    for key in (
                        "species",
                        "formula",
                        "adduct",
                        "parent_feature_id",
                        "isotope_feature_id",
                        "order",
                        "sample",
                        "predicted_mz",
                    )
                )
                isotope_groups.setdefault(key, []).append(row)
            grouped = list(isotope_groups.values())
            isotope_slice = relation_labels(
                project,
                relations[values["relation_offset"] : values["relation_offset"] + values["limit"]],
            )
            for rel in isotope_slice:
                parent_row = by_candidate_id.get(rel.get("parent_candidate_id"))
                rel["species"] = (
                    record_species(parent_row)
                    if parent_row is not None
                    else record_species(
                        {"COMMON_NAME": rel.get("name", ""), "FORMULA": rel.get("formula", "")}
                    )
                )
            isotope_table = table_view(
                pd.DataFrame(isotope_slice),
                limit=values["limit"],
            )
            isotope_table["total"] = len(relations)
            return {
                "candidate_groups": candidate_groups,
                "candidate_group_total": len(all_groups),
                "feature_candidate_groups": feature_candidate_groups,
                "feature_candidate_group_total": len(review_groups_all),
                "version": version["id"],
                "parameters": version["parameters"],
                "rules": version["rules"],
                "database": version["database"],
                "intensity_layer": version["intensity_layer"],
                "features": [
                    {
                        "id": f,
                        "mz": float(feature_mz[f]),
                        "candidates": counts.get(f, 0),
                        "isotope": f in matched,
                        "reviewed": f in version["reviewed_features"],
                    }
                    for f in ids
                ],
                "candidates": table,
                "feature_candidates": review_table,
                "isotopes": isotope_table,
                "isotope_groups": {
                    "total": len(grouped),
                    "rows": grouped[
                        values["relation_offset"] : values["relation_offset"] + values["limit"]
                    ],
                },
                "selected": deepcopy(version["selected"]),
                "annotation_names": deepcopy(version.get("annotation_names", {})),
                "linked_annotations": deepcopy(version.get("linked_annotations", {})),
                "adduct_relations": deepcopy(version.get("adduct_relations", [])),
                "review_conflicts": deepcopy(version.get("review_conflicts", [])),
                "review_revision": version.get("review_revision", 0),
                "audit": deepcopy(version.get("audit", [])),
                "suggested": [
                    r["candidate_id"]
                    for r in version["candidates"]
                    if r["feature_id"] == values["feature_id"] and r["top_ranked"]
                ],
                "diagnostics": version["diagnostics"],
                "classification": {
                    key: sorted({r[key] for r in version["candidates"] if r[key]})
                    for key in ("CATEGORY", "MAIN_CLASS", "SUB_CLASS")
                },
                "classification_tree": [
                    {"CATEGORY": a, "MAIN_CLASS": b, "SUB_CLASS": c}
                    for a, b, c in sorted(
                        {
                            (r["CATEGORY"], r["MAIN_CLASS"], r["SUB_CLASS"])
                            for r in version["candidates"]
                        }
                    )
                ],
                "total_features": data.n_vars,
                "chart_view": version.get("network", {}).get("view", {}),
                "chart_filters": version.get("network", {}).get("chart_filters", {}),
                "network_parameters": version.get("network", {}).get("parameters"),
            }

    def lipid_charts(self, identity, revision, version_id, filters, view, source=""):
        with self.access(identity) as workspace:
            workspace.check(revision)
            project = workspace.require_project()
            data, _ = feature_source(project, source)
            _, version = selected_version(project, data, version_id, source)
            if filters["adduct_mode"] == "specified" and not filters["adducts"]:
                raise ValueError("请指定保留的加合物。")
            ids = filtered_feature_ids(data, version, filters)
            mz = dict(
                zip(
                    data.var_names,
                    np.asarray(data.var.get("mz", data.var_names), dtype=float),
                    strict=True,
                )
            )
            return annotation_charts(
                version, ids, mz, filtered_candidates(version, filters), filters, view
            )

    def lipid_chart_view(self, identity, revision, version_id, filters, view, source=""):
        def action(version, _candidate):
            if "network" not in version:
                raise ValueError("旧版本未计算相关网络，请重新运行注释。")
            version["network"]["view"] = view
            version["network"]["chart_filters"] = filters

        # Validate scope and filters before committing the display settings.
        self.lipid_charts(identity, revision, version_id, filters, view, source)
        return self.lipid_edit(identity, revision, version_id, action, source)

    def lipid_representative(
        self, identity, revision, version_id, database_id, feature_id, source=""
    ):
        def action(version, _candidate):
            if "network" not in version:
                raise ValueError("请重新运行注释以计算相关网络。")
            _, groups, _ = representatives(version)
            if database_id not in groups or (feature_id and feature_id not in groups[database_id]):
                raise ValueError("代表特征必须无歧义地属于所选数据库分子。")
            if feature_id:
                version["network"]["representatives"][database_id] = feature_id
            else:
                version["network"]["representatives"].pop(database_id, None)

        return self.lipid_edit(identity, revision, version_id, action, source)

    def lipid_export(
        self,
        identity,
        revision,
        version_id,
        filters,
        kind,
        view=None,
        sorting=None,
        source="",
        *,
        preview=None,
    ):
        with self.access(identity) as workspace:
            workspace.check(revision)
            project = workspace.require_project()
            data, _ = feature_source(project, source)
            _, version = selected_version(project, data, version_id, source)
            if filters["adduct_mode"] == "specified" and not filters["adducts"]:
                raise ValueError("请指定保留的加合物。")
            ids = filtered_feature_ids(data, version, filters)
            if kind in {
                "charts",
                "pie",
                "feature_nodes",
                "feature_edges",
                "molecule_nodes",
                "molecule_edges",
                "network_evidence",
            }:
                view = dict(view or {})
                view["node_limit"] = max(data.n_vars, 1)
                if kind.startswith("feature_"):
                    view["graph"] = "feature"
                elif kind.startswith("molecule_"):
                    view["graph"] = "molecule"
                mz = dict(
                    zip(
                        data.var_names,
                        np.asarray(data.var.get("mz", data.var_names), dtype=float),
                        strict=True,
                    )
                )
                charts = annotation_charts(
                    version, ids, mz, filtered_candidates(version, filters), filters, view
                )
                if kind == "charts":
                    return json.dumps(
                        charts, ensure_ascii=False, allow_nan=False
                    ).encode(), "application/json"
                if kind == "pie":
                    rows = [
                        {
                            **r,
                            "denominator": charts["pie"]["denominator"],
                            "level": charts["pie"]["level"],
                            "candidate_mode": charts["pie"]["candidate_mode"],
                            "filters": filters,
                        }
                        for r in charts["pie"]["counts"]
                    ]
                elif kind == "network_evidence":
                    rows = charts.get("evidence", [])
                else:
                    graph = charts["network"]
                    if graph is None:
                        raise ValueError("旧版本未计算相关网络，请重新运行。")
                    rows = [
                        {
                            **r,
                            "layer": graph["layer"],
                            "method": graph["method"],
                            "scope": graph["scope"],
                            "annotation_version": version_id,
                            "parameters": graph["parameters"],
                            "filters": filters,
                        }
                        for r in graph["nodes" if kind.endswith("nodes") else "edges"]
                    ]
                # Nested evidence is encoded as JSON inside CSV, retaining every sample.
                columns = {
                    "pie": ["classification", "count", "denominator", "level"],
                    "network_evidence": [
                        "source",
                        "target",
                        "type",
                        "candidate_ids",
                        "samples",
                        "consensus",
                    ],
                }
                frame = (
                    pd.DataFrame(rows)
                    if rows
                    else pd.DataFrame(
                        columns=columns.get(
                            kind,
                            [
                                "id",
                                "source",
                                "target",
                                "layer",
                                "method",
                                "scope",
                                "annotation_version",
                            ],
                        )
                    )
                )
                for column in frame:
                    frame[column] = frame[column].map(
                        lambda v: (
                            json.dumps(v, ensure_ascii=False, allow_nan=False)
                            if isinstance(v, (dict, list))
                            else v
                        )
                    )
                return frame.to_csv(index=False).encode(), "text/csv; charset=utf-8"
            if kind == "matrix":
                from .matrix_export import matrix_csv

                if feature_only(data):
                    raise ValueError("当前仅有特征表，未提供可导出的定量矩阵。")
                return matrix_csv(data, features=ids, preview=preview), "text/csv; charset=utf-8"
            if kind == "candidates":
                rows = [
                    {**r, **lipid_display_fields(r)}
                    for r in filtered_candidates(version, filters)
                    if r["feature_id"] in ids
                ]
            elif kind == "isotopes":
                # Full relationships remain auditable even if their feature is hidden from the matrix.
                rows = relation_labels(project, version["relations"])
                by_candidate = {row["candidate_id"]: row for row in version["candidates"]}
                from scMM.util.lipid_evidence import ms2_status

                rows = [
                    {
                        **row,
                        **lipid_display_fields(by_candidate[row["parent_candidate_id"]]),
                        **{
                            key: by_candidate[row["parent_candidate_id"]].get(
                                key, [] if key == "ms2_evidence" else ""
                            )
                            for key in (
                                "database_record_id",
                                "database_sha256",
                                "database_source",
                                "database_filename",
                                "source_ms2_status",
                                "ms2_evidence",
                            )
                        },
                        "ms2_status": ms2_status(
                            by_candidate[row["parent_candidate_id"]],
                            input_identity=version["input_identity"],
                        ),
                        "ms2_scope_feature_id": row["parent_feature_id"],
                        "parent_annotation_name": version.get("annotation_names", {}).get(
                            row["parent_feature_id"], ""
                        ),
                        "isotope_annotation_name": version.get("annotation_names", {}).get(
                            row["isotope_feature_id"], ""
                        ),
                    }
                    for row in rows
                ]
            else:
                return json.dumps(
                    version["rules"], ensure_ascii=False, indent=2
                ).encode(), "application/json"
            from .lipid_sorting import intensity_sort, sorted_rows

            sorting = sorting or {}
            prefix = "candidate" if kind == "candidates" else "relation"
            if sorting.get(f"{prefix}_sort") == "intensity":
                rows = intensity_sort(data, version, rows, isotope=prefix == "relation")
            rows = sorted_rows(
                rows,
                sorting.get(f"{prefix}_sort", "recommended"),
                sorting.get(f"{prefix}_descending", False),
            )
            frame = pd.DataFrame(rows)
            if kind == "candidates" and not frame.empty:
                frame["annotation_name"] = (
                    frame["feature_id"].map(version.get("annotation_names", {})).fillna("")
                )
            if "ms2_evidence" in frame:
                frame["ms2_evidence"] = frame["ms2_evidence"].map(
                    lambda value: json.dumps(value, ensure_ascii=False)
                )
            if frame.empty:
                columns = (
                    "candidate_id feature_id name formula database_id database_record_id database_sha256 database_source database_filename adduct ppm_error ppm_band class_score adduct_score ms2_status ms2_evidence annotation_name"
                    if kind == "candidates"
                    else "relation_id parent_feature_id isotope_feature_id name formula adduct sample sample_name order theoretical_ratio observed_ratio matched review database_record_id database_sha256 database_source database_filename ms2_status ms2_evidence ms2_scope_feature_id parent_annotation_name isotope_annotation_name"
                )
                frame = pd.DataFrame(columns=[*columns.split(), "species", "chain_length"])
            return frame.to_csv(index=False).encode(), "text/csv; charset=utf-8"


def version_changes(before, after):
    """Compare stable candidate IDs, ranking and explicit feature decisions."""

    def collect(version):
        values = {}
        for row in version["candidates"]:
            values.setdefault(row["feature_id"], []).append(row["candidate_id"])
        return values

    def review(version, key):
        return (
            key in version["selected"],
            sorted(version["selected"].get(key, [])),
            version.get("annotation_names", {}).get(key, ""),
            key in version.get("reviewed_features", []),
        )

    old, new = collect(before), collect(after)
    keys = set(old) | set(new)
    for version in (before, after):
        for field in ("selected", "annotation_names", "reviewed_features"):
            keys.update(version.get(field, []))
    changes = []
    for key in sorted(keys):
        a, b = old.get(key, []), new.get(key, [])
        left, right = set(a), set(b)
        added, removed = len(right - left), len(left - right)
        ranked = [i for i in a if i in right] != [i for i in b if i in left]
        changed = review(before, key) != review(after, key)
        if added or removed or ranked or changed:
            changes.append(
                dict(feature=key, added=added, removed=removed, ranked=ranked, review=changed)
            )
    return changes
