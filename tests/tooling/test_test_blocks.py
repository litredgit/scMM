"""Selection regressions use tiny synthetic repositories; no scientific pipeline runs."""

import ast
import json
import subprocess

import pytest

from scripts.test_blocks import (
    CONFIG,
    ROOT,
    changed_files,
    ci_range,
    commands,
    document_inputs,
    lightweight,
    main,
    matches,
    select,
)

CONFIGURATION = json.loads(CONFIG.read_text(encoding="utf-8"))


def test_path_rules_match_repository_files():
    files = (
        subprocess.check_output(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"], cwd=ROOT
        )
        .decode()
        .split("\0")
    )
    patterns = {p for block in CONFIGURATION["blocks"].values() for p in block["sources"]}
    for key in ("support", "shared", "package_sources", "frontend_sources", "format_sources"):
        patterns.update(CONFIGURATION[key])
    # Generated wheel assets and a license file are recognized when present.
    missing = {p for p in patterns if not any(matches(file, [p]) for file in files)}
    assert missing <= {"scMM/api/static/*", "LICENSE*"}


def plan(*files):
    return select(files, CONFIGURATION)


def test_shared_frontend_changes_include_assistant_browser_checks():
    for path in (
        "frontend/src/stores/workspace.ts",
        "frontend/src/components/PlotView.vue",
        "frontend/src/router/index.ts",
    ):
        assert "browser-ai" in plan(path)["selected"]


@pytest.mark.parametrize(
    "file,expected",
    [
        ("docs/extraction.md", {"docs", "browser-navigation"}),
        ("docs/appendix/lipid-rule-review.md", {"docs", "browser-navigation"}),
        ("docs/images/web-workflow.svg", {"docs", "browser-navigation"}),
        ("docs/validation/ion-engineering.json", {"docs"}),
        ("frontend/src/features/monitor/MonitorPage.vue", {"browser-monitor"}),
        ("tests/domain/test_normalize.py", {"data"}),
        ("frontend/tests/lipids.spec.ts", {"browser-lipids"}),
        ("tests/support/lipids.py", {"annotation", "api-lipids"}),
        ("tests/support/method_package.py", {"api", "browser-workflow"}),
    ],
)
def test_changes_select_only_affected_blocks(file, expected):
    selected = plan(file)
    assert set(selected["selected"]) == expected
    assert set(selected["skipped"]).isdisjoint(expected)
    assert set(selected["selected"]) | set(selected["skipped"]) == set(CONFIGURATION["blocks"])
    if file.endswith(".md") or file.startswith("tests/"):
        assert not selected["package"]
        assert selected["frontend"] == any(
            CONFIGURATION["blocks"][name]["kind"] == "browser" for name in expected
        )
    if file.startswith("frontend/"):
        assert not selected["python_paths"] and not selected["doc_paths"]


def test_source_dependencies_expand_but_tests_and_fixtures_do_not():
    preview = plan("scMM/application/preview_cache.py")
    assert {"processing", "projects"} <= set(preview["selected"])
    assert "tests/application/test_text_encoding.py" in preview["python_paths"]
    data = plan("scMM/file/data.py")
    assert {
        "data",
        "processing",
        "workbench",
        "projects",
        "api",
        "api-lipids",
        "browser-workflow",
    } <= set(data["selected"])
    reporting = plan("scMM/application/reporting.py")
    assert {"api", "browser-workflow"} <= set(reporting["selected"])
    assert not any(
        "UNMAPPED" in reason for reasons in reporting["reasons"].values() for reason in reasons
    )
    assert "auth" not in data["selected"]
    assert "browser-auth" not in data["selected"]
    assert plan("tests/application/test_projects.py")["extras"] == []
    assert plan("tests/application/test_workbench_state.py")["extras"] == []
    assert "analysis" not in data["selected"]  # Algorithms don't consume CyESIData.
    assert data["package"] and data["frontend"]
    assert set(plan("tests/support/project.py")["selected"]) == {
        "ai",
        "processing",
        "projects",
        "api",
        "api-raw",
        "api-lipids",
        "api-time",
        "api-ions",
    }
    assert set(plan("tests/api/conftest.py")["selected"]) == {
        "api-ions",
        "api",
        "api-raw",
        "api-lipids",
        "api-time",
    }
    locked = plan("uv.lock")
    assert set(locked["selected"]) == {
        n for n, b in CONFIGURATION["blocks"].items() if b["kind"] != "docs"
    }
    assert "notebook" not in locked["extras"]


def test_unknown_paths_report_uncertainty_instead_of_silent_skip():
    selected = plan("scMM/analysis/new_algorithm.py")
    assert "analysis" in selected["selected"]
    unknown = plan("scMM/new_area/algorithm.py")
    assert unknown["python_paths"]
    assert any(
        "UNMAPPED" in reason for reasons in unknown["reasons"].values() for reason in reasons
    )
    with pytest.raises(ValueError, match="Unmapped change"):
        plan("unmapped_executable.sh")


def test_inventory_and_dependency_mapping_are_complete():
    blocks = CONFIGURATION["blocks"]
    paths = [p for b in blocks.values() for p in b["tests"]]
    actual = {p.relative_to(ROOT).as_posix() for p in (ROOT / "tests").rglob("test_*.py")}
    actual |= {p.relative_to(ROOT).as_posix() for p in (ROOT / "frontend/tests").glob("*.spec.ts")}
    assert len(paths) == len(set(paths))
    assert set(paths) == actual
    for b in blocks.values():
        assert set(b["downstream"]) <= blocks.keys()
    for names in [*CONFIGURATION["support"].values(), *CONFIGURATION["shared"].values()]:
        assert set(names) <= blocks.keys()
    for path in (ROOT / "scMM").rglob("*.py"):
        if "static" not in path.parts:
            selected = plan(path.relative_to(ROOT).as_posix())
            assert not any(
                "UNMAPPED" in reason
                for reasons in selected["reasons"].values()
                for reason in reasons
            ), path
    # No test imports another test; helpers are explicit imports from support.
    for path in (ROOT / "tests").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom):
                assert not (
                    (node.module or "").startswith(("tests.", "test_"))
                    and any(p.startswith("test_") for p in (node.module or "").split("."))
                ), path


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args]).decode().strip()


@pytest.fixture
def repository(tmp_path):
    git(tmp_path, "init", "-qb", "main")
    git(tmp_path, "config", "user.email", "tests@example.invalid")
    git(tmp_path, "config", "user.name", "Test")
    (tmp_path / "base.txt").write_text("base")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "base")
    return tmp_path


def commit(root, name):
    (root / name).write_text(name)
    git(root, "add", ".")
    git(root, "commit", "-qm", name)
    return git(root, "rev-parse", "HEAD")


def test_push_includes_all_commits_pr_uses_merge_base_and_initial_push_all_files(repository):
    base = git(repository, "rev-parse", "HEAD")
    git(repository, "checkout", "-qb", "feature")
    commit(repository, "first.py")
    head = commit(repository, "second.py")
    before, after = ci_range({"before": base, "after": head}, root=repository)
    assert changed_files(before, after, root=repository) == ["first.py", "second.py"]
    git(repository, "checkout", "-q", "main")
    advanced_base = commit(repository, "unrelated.py")
    before, after = ci_range(
        {"pull_request": {"base": {"sha": advanced_base}, "head": {"sha": head}}}, root=repository
    )
    assert before == base
    assert changed_files(before, after, root=repository) == ["first.py", "second.py"]
    assert set(changed_files("0" * 40, head, root=repository)) == {
        "base.txt",
        "first.py",
        "second.py",
    }


def test_local_includes_staged_unstaged_untracked_and_both_rename_paths(repository):
    (repository / "base.txt").rename(repository / "renamed.txt")
    git(repository, "add", ".")
    (repository / "unstaged.py").write_text("new")
    assert changed_files(root=repository) == ["base.txt", "renamed.txt", "unstaged.py"]
    (repository / "renamed.txt").write_text("edited after staging")
    assert changed_files(root=repository) == ["base.txt", "renamed.txt", "unstaged.py"]


def test_commands_keep_warnings_as_errors_and_no_unselected_execution(tmp_path, capsys):
    selected = plan("frontend/tests/lipids.spec.ts")
    assert list(commands(selected, "python")) == []
    assert next(commands(selected, "browser"))[-1] == "lipids.spec.ts"
    assert next(commands(plan("tests/domain/test_peak.py"), "python"))[3:6] == [
        "-q",
        "-W",
        "error",
    ]
    output = tmp_path / "plan.json"
    assert main(["--block", "data", "--write-plan", str(output)]) == 0
    loaded = json.loads(output.read_text())
    assert loaded["selected"] == ["data"]
    assert "Skipped blocks:" in capsys.readouterr().out
    assert main(["--files", "unknown.sh"]) == 1


def test_related_documents_include_reverse_link_targets():
    related = set(document_inputs(["docs/development.md"]))
    assert {
        "docs/development.md",
        "docs/appendix/README.md",
        "docs/validation/README.md",
    } <= related
    assert "docs/appendix/lipid-rule-review.md" in document_inputs(["docs/annotation.md"])
    all_documents = document_inputs(["tests/tooling/test_documentation.py"])
    assert {
        "docs/validation/README.md",
        "docs/appendix/README.md",
        "docs/appendix/lipid-rule-review.md",
        "docs/appendix/statistical-method-notes.md",
    } <= set(all_documents)


def test_support_mapping_matches_actual_transitive_consumers():
    blocks = CONFIGURATION["blocks"]

    def imports(path):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        modules = {
            node.module
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom)
            and node.module
            and node.module.startswith("tests.support.")
        }
        if any(
            isinstance(node, ast.FunctionDef)
            and any(arg.arg == "workflow" for arg in node.args.args)
            for node in ast.walk(tree)
        ):
            modules.add("tests.support.workflow")
        return {ROOT / (module.replace(".", "/") + ".py") for module in modules}

    for helper in (ROOT / "tests/support").glob("*.py"):
        if helper.name == "__init__.py":
            continue
        actual = set()
        for name, block in blocks.items():
            if block["kind"] != "python":
                continue
            pending = [ROOT / p for p in block["tests"]]
            seen = set()
            while pending:
                path = pending.pop()
                if path in seen:
                    continue
                seen.add(path)
                pending.extend(imports(path))
            if helper in seen:
                actual.add(name)
        declared = set(CONFIGURATION["support"][helper.relative_to(ROOT).as_posix()])
        browser = {name for name in declared if blocks[name]["kind"] == "browser"}
        assert not browser or helper in imports(ROOT / "frontend/tests/server.py"), helper
        assert actual == declared - browser, helper


def test_format_configuration_needs_only_formatter_and_all_tracked_inputs_are_mapped():
    selected = plan("frontend/.prettierrc.json")
    assert selected["selected"] == []
    assert selected["node"] and selected["format_all"]
    assert not selected["frontend"] and not selected["package"]
    assert len(list(commands(selected, "frontend"))) == 1
    assert "src/App.vue" in selected["format_paths"]
    names = git(ROOT, "ls-files", "-z").split("\0")
    # The old flat tests are aliases during this migration. All tracked paths,
    # including formatter metadata, must work on a branch's first push.
    assert select(names, CONFIGURATION)["selected"]


def test_scientific_storage_release_and_shared_ui_require_full_ci():
    from scripts.test_blocks import needs_full_ci

    for name in (
        "scMM/analysis/statistics.py",
        "scMM/application/projects.py",
        "scripts/scmm_env.py",
        "frontend/src/components/PlotView.vue",
    ):
        assert needs_full_ci([name])
    assert not needs_full_ci(["docs/statistics.md"])


def test_lightweight_ci_keeps_affected_python_but_no_browser_or_package():
    full = plan("scMM/application/time_analysis.py")
    selected = lightweight(full)
    assert selected["python_paths"] == full["python_paths"]
    assert "tests/application/test_time_analysis.py" in selected["python_paths"]
    assert not selected["browser_paths"] and not selected["package"]
    assert selected["extras"] == full["extras"]
    assert list(commands(selected, "browser")) == list(commands(selected, "package")) == []
    assert list(commands(selected, "artifacts")) == []
    assert list(commands(selected, "frontend")) == []
    frontend = lightweight(plan("frontend/src/components/PlotView.vue"))
    assert list(commands(frontend, "frontend"))[-1][-1] == "typecheck"
    assert frontend["node"]
    assert not lightweight(plan("docs/extraction.md"))["python_paths"]
    # The same local plan retains the full affected regression and build.
    assert plan("scMM/application/time_analysis.py")["package"]


def test_lipid_controller_and_time_adapters_do_not_select_unrelated_features():
    assert plan("frontend/src/features/annotation/useLipidRules.ts")["selected"] == [
        "browser-lipids"
    ]
    selected = plan("scMM/application/time_inputs.py")
    assert {"time", "api-time"} <= set(selected["selected"])
    assert not {"auth", "monitor", "api-lipids", "workbench"} & set(selected["selected"])
    assert "api-time" in plan("scMM/application/web_workspace.py")["selected"]


@pytest.mark.parametrize(
    "path",
    [
        "frontend/scripts/generate-api-types.mjs",
        "frontend/unit/core.test.ts",
        "frontend/src/features/preprocess/QCComparison.vue",
    ],
)
def test_frontend_only_paths_select_frontend_without_python(path):
    selected = lightweight(plan(path))
    assert selected["frontend"] and not selected["python_paths"]
    assert not selected["doc_paths"]
    assert not any("UNMAPPED" in q for r in selected["reasons"].values() for q in r)


def test_full_pr_keeps_changed_source_scan_and_lint():
    path = "scMM/application/workbench.py"
    selected = select([path], CONFIGURATION, all_blocks=True)
    assert selected["lint_paths"] == [path]
    assert list(commands(selected, "lint"))
    assert next(commands(selected, "scan"))[-1] == path
    manually = select([], CONFIGURATION, all_blocks=True)
    assert manually["lint_paths"] and list(commands(manually, "scan"))


def test_final_audit_shared_rules_cover_documents_ions_and_styles():
    assert "time" in plan("scMM/application/job_runner.py")["selected"]
    assert "projects" in plan("scMM/application/sqlite_store.py")["selected"]
    for path in (
        "frontend/tests/fixtures.ts",
        "frontend/src/api/viewState.ts",
        "frontend/src/components/DataTable.vue",
    ):
        assert "browser-ions" in plan(path)["selected"]
    browser_blocks = {
        name for name, block in CONFIGURATION["blocks"].items() if block["kind"] == "browser"
    }
    for path in ("frontend/src/styles.css", "frontend/src/styles/components.css"):
        selection = plan(path)
        assert set(selection["selected"]) == browser_blocks
        assert not selection["python_paths"]
    for path in (
        "scMM/application/ai_docs.py",
        "frontend/src/features/documentation/documentation.ts",
    ):
        assert plan(path)["doc_paths"] == ["tests/tooling/test_documentation.py"]


def test_ci_label_events_check_the_label_that_was_added():
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    changes = workflow.split("\n  changes:\n", 1)[1]
    assert changes.splitlines()[0].strip() == (
        "if: github.event.action != 'labeled' || github.event.label.name == 'full-ci'"
    )
