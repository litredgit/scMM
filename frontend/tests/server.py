"""Ephemeral synthetic server for browser tests; never opens user projects."""

import json
import os
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
import pyopenms as oms
import uvicorn
from anndata import AnnData

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


from scMM.api.app import create_app
from scMM.application.auth import AuthStore
from scMM.application.storage import StorageRoot


def main():
    with ExitStack() as cleanup:
        root = Path(cleanup.enter_context(TemporaryDirectory(prefix="scmm-vue-e2e-")))
        volume = os.environ.get("SCMM_E2E_PROJECT_VOLUME")
        project_volume = (
            Path(cleanup.enter_context(TemporaryDirectory(prefix=".scmm-e2e-", dir=volume)))
            if volume
            else root
        )
        static = os.environ.get("SCMM_TEST_STATIC_ROOT")
        if not static:
            # Standalone specs must not silently consume a previous local build.
            static = str(root / "static")
            subprocess.run(
                [
                    "npm",
                    "--prefix",
                    str(Path(__file__).resolve().parents[1]),
                    "exec",
                    "--",
                    "vite",
                    "build",
                    "--outDir",
                    static,
                ],
                cwd=Path(__file__).resolve().parents[1],
                check=True,
                stdout=subprocess.DEVNULL,
            )
        raw, results = root / "raw", root / "results"
        projects = project_volume / "projects"
        recycle = project_volume / "recycle"
        for directory in (raw, results, projects):
            directory.mkdir()
        for name in ("alpha.mzML", "beta.mzXML"):
            (raw / name).write_text("Synthetic sample, not used for extraction")
        spectra = []
        for i in range(31):
            spectrum = oms.MSSpectrum()
            spectrum.setMSLevel(1)
            spectrum.setRT(float(i))
            spectrum.set_peaks(
                (
                    np.array([149.9, 150.0, 150.1]),
                    np.array([0.0, 20.0 if i in {8, 22} else 1.0, 0.0]),
                )
            )
            spectra.append(spectrum)
        from scMM.file.io import save_spectra

        save_spectra(spectra, raw / "extract.mzML")
        data = AnnData(
            np.arange(1.0, 25.0).reshape(6, 4),
            obs=pd.DataFrame(
                {"sample": ["alpha"] * 3 + ["beta"] * 3, "group": ["对照"] * 3 + ["处理"] * 3},
                index=[f"cell{i}" for i in range(6)],
            ),
        )
        data.write_h5ad(results / "example.h5ad")
        rng = np.random.default_rng(12)
        analysis = AnnData(
            rng.uniform(1, 10, (64, 8)),
            obs=pd.DataFrame(
                {
                    "sample": np.repeat([f"s{i}" for i in range(8)], 8),
                    "group": ["a"] * 32 + ["b"] * 32,
                    "subject": np.repeat([f"s{i}" for i in range(8)], 8),
                },
                index=[f"c{i}" for i in range(64)],
            ),
            var=pd.DataFrame({"mz": np.arange(8.0) + 150}, index=[f"f{i}" for i in range(8)]),
        )
        analysis.X[:32, 0] *= 5
        analysis.write_h5ad(results / "analysis.h5ad")
        time_data = AnnData(
            np.random.default_rng(12).normal(size=(40, 6)),
            obs=pd.DataFrame({"time": np.linspace(0, 1, 40)}, index=[f"c{i}" for i in range(40)]),
            var=pd.DataFrame({"mz": np.arange(150.0, 156.0)}, index=[f"f{i}" for i in range(6)]),
        )
        time_data.write_h5ad(results / "time.h5ad")
        from scMM.application.time_analysis import trajectory

        time_data.obsm["X_fixture"] = time_data.X[:, :2].copy()
        trajectory(
            time_data,
            key="stored_trajectory",
            coordinate_key="X_fixture",
            time_key="time",
            time_kind="normalized_time",
            unit="unitless",
            window_size=8,
            step_size=5,
            min_cells_per_window=3,
        )
        time_data.write_h5ad(results / "stored-time.h5ad")
        merge_left = AnnData(
            np.array([[1.123456789012345, 2.0], [3.0, 4.0]]),
            obs=pd.DataFrame(
                {
                    "sample": ["left-" + "A" * 40 + "1", "left-" + "A" * 40 + "2"],
                    "group": ["A", "A"],
                    "time": [0.0, 1.0],
                },
                index=["c0", "c1"],
            ),
            var=pd.DataFrame({"mz": [100.0, 200.0]}, index=["f0", "f1"]),
        )
        merge_left.layers["signal"] = merge_left.X * 2
        merge_left.raw = merge_left.copy()
        merge_right = AnnData(
            np.array([[5.0, 6.0]]),
            obs=pd.DataFrame({"sample": ["right"], "group": ["B"], "time": [2.0]}, index=["c0"]),
            var=pd.DataFrame({"mz": [100.0001, 300.0]}, index=["f0", "f2"]),
        )
        merge_left.write_h5ad(results / "merge-left.h5ad")
        merge_right.write_h5ad(results / "merge-right.h5ad")
        # Local synthetic lipid database and peaks: browser tests never download LMSD.
        from scMM.util.lipid_isotopes import adduct_shift, resolved_distribution

        formula = "C10H20"
        mass = oms.EmpiricalFormula(formula).getMonoWeight()
        protonated = mass + adduct_shift("[M+H]+")
        peak = resolved_distribution(formula, "[M+H]+", 3, protonated, 35000)[0]
        parent = np.linspace(100.0, 1000.0, 40)
        lipids = AnnData(
            np.column_stack([parent, parent * peak["ratio"], parent * 0.3, parent * 0.1]),
            obs=pd.DataFrame(
                {"sample": np.repeat(["a", "b"], 20), "group": np.repeat(["A", "B"], 20)},
                index=[f"lipid-cell{i}" for i in range(40)],
            ),
            var=pd.DataFrame(
                {"mz": [protonated, peak["mz"], mass + adduct_shift("[M+Na]+"), 300.0]},
                index=["f_h", "f_iso", "f_na", "f_unknown"],
            ),
        )
        from scMM.util.intensity import write_intensity_states

        write_intensity_states(lipids, {"X": "raw"})
        lipids.write_h5ad(results / "lipids.h5ad")
        database = root / "lipid-database"
        database.mkdir()
        records = []
        for i, name in enumerate(["Synthetic lipid A", "Synthetic lipid B"], 1):
            properties = {
                "LM_ID": f"LMGP0101000{i}",
                "NAME": name,
                "EXACT_MASS": str(mass),
                "FORMULA": formula,
                "CATEGORY": "Glycerophospholipids [GP]",
                "MAIN_CLASS": "Glycerophosphocholines [GP01]",
                "ABBREVIATION": "PC 10:0",
            }
            records.append(
                name
                + "\n  synthetic\n\n"
                + "".join(f">  <{key}>\n{value}\n\n" for key, value in properties.items())
                + "$$$$\n"
            )
        (database / "synthetic.sdf").write_text("".join(records))
        from tests.support.lipids import sdf_record, write_annotation_acquisition

        write_annotation_acquisition(raw / "annotation-profile.mzML")
        (database / "zz-profile.sdf").write_text(
            sdf_record("LMGP01010021", "C42H80NO8P", "PC 34:2", "PC 34:2")
            + sdf_record("LMGP01010023", "C42H80NO8P", "PC 16:0/18:2", "PC 34:2")
            + sdf_record("LMGP01010022", "C42H82NO8P", "PC 34:1", "PC 34:1")
        )
        os.environ["SCMM_LIPID_DATABASE_DIR"] = str(database)
        os.environ["SCMM_PREFERENCES"] = str(root / "preferences.json")
        from scMM.application.web_lipids import rules_presets

        rules_root = Path(__file__).resolve().parents[2] / "scMM/resources/lipid_rules"
        rule_files = sorted(rules_root.glob("*.review-v1.json"))
        expected = {json.loads(path.read_text(encoding="utf-8"))["name"] for path in rule_files}
        if not expected or not expected.issubset(rules_presets()):
            raise RuntimeError("Synthetic browser fixtures require the bundled review rules")
        auth, initial = AuthStore.initialize(root / "auth.sqlite3", "browser")
        _, principal = auth.login("browser", initial, "local")
        auth.change_password(
            principal, "", os.environ.get("SCMM_E2E_PASSWORD", "Synthetic browser passphrase")
        )
        from scMM.application.monitor_store import MonitorStore
        from scMM.application.server_config import DEFAULTS, ServerConfig

        MonitorStore.initialize(root / "monitor.sqlite3")
        for folder in (root / "cache", root / "temp", recycle):
            folder.mkdir()
        private_config = root / "private/server.json"
        private_config.parent.mkdir()
        values = {
            **DEFAULTS,
            "cookie_name": "scmm_e2e",
            "cookie_secure": False,
            "auth_db": str(root / "auth.sqlite3"),
            "monitor_db": str(root / "monitor.sqlite3"),
            "retention_db": str(root / "retention.sqlite3"),
            "storage": {"Raw": str(raw)},
            "output": {"Results": str(results)},
            "project_root": str(projects),
            "cache_root": str(root / "cache"),
            "temp_root": str(root / "temp"),
            "recycle_root": str(recycle),
            "preferences": str(root / "preferences.json"),
            "lipid_database_dir": str(database),
            "enabled_plugins": json.loads(
                os.environ.get("SCMM_E2E_ENABLED_PLUGINS", '["network", "supervised", "time"]')
            ),
        }
        if "fixture-methods" in values["enabled_plugins"]:
            from tests.support.method_package import install_method_package

            site = str(install_method_package(root / "method-site"))
            sys.path.insert(0, site)
            os.environ["PYTHONPATH"] = os.pathsep.join(
                filter(None, (site, os.environ.get("PYTHONPATH")))
            )
        private_config.write_text(json.dumps(values))
        private_config.chmod(0o600)
        app = create_app(
            [StorageRoot("Raw", raw)],
            [StorageRoot("Results", results)],
            project_root=projects,
            static_root=static,
            auth_store=auth,
            server_config=ServerConfig(values, private_config).validate(),
        )
        # Closed synthetic project for reviewing/removing a paired cache in the UI.
        retention_project = app.state.workspaces.store.create("策略配对缓存合成项目")
        shared = retention_project.folder / "processing" / f"shared-{'b' * 64}.npy"
        np.save(shared, np.array([150.123456789]))
        shared.with_suffix(".json").write_text('{"synthetic":true}')
        from scMM.application.preview_cache import file_identity
        from scMM.application.project_batch import preflight, run_batch
        from scMM.application.projects import write_json

        comparison = app.state.workspaces.store.create("两批次比较合成项目")
        comparison.add_files(app.state.workspaces.storage, "Raw", ["extract.mzML"])
        comparison.samples[0]["name"] = "中文样本"
        comparison.manifest["parameters"].update(
            ref_mz=150,
            mz_min=140,
            mz_max=160,
            extraction_method="snr_v1",
            reference_ppm_tol=50,
            baseline_filter_size=5,
            n_jobs=1,
            ppm_tol=500,
            resolution=5000,
            resample_points_per_fwhm=2,
            cell_min_signal=0,
        )
        for index in range(2):
            comparison.manifest["parameters"]["cell_snr"] = 5 + index
            request = preflight(comparison, app.state.workspaces.storage)
            request["created_at"] = f"2026-10-29T00:00:0{index}Z"
            for sample in request["samples"]:
                sample["input_identity"] = file_identity(sample["path"])
            folder = comparison.folder / "processing" / f"synthetic-batch-{index}"
            folder.mkdir()
            write_json(folder / "request.json", request)
            run_batch(folder / "state.json")
        app.state.workspaces.store.save(comparison)
        # AI uses real encrypted settings and HTTP routes, with a synthetic upstream.
        # No user credentials or external model service are needed by browser tests.
        import asyncio

        import httpx

        from scMM.application.ai_client import ChatClient, normalize_url
        from scMM.application.ai_config import AIConfigStore

        app.state.ai_config = AIConfigStore.initialize(
            root / "private-ai.sqlite3", root / "keys/ai.key"
        )

        class SyntheticPolicy:
            async def target(self, value):
                normalize_url(value)
                return (
                    "https://127.0.0.1/v1/chat/completions",
                    "synthetic.example",
                    "synthetic.example",
                )

        class SyntheticStream(httpx.AsyncByteStream):
            def __init__(self, chunks, delay):
                self.chunks = chunks
                self.delay = delay

            async def __aiter__(self):
                for index, content in enumerate(self.chunks):
                    if index:
                        await asyncio.sleep(self.delay)
                    event = json.dumps({"choices": [{"delta": {"content": content}}]})
                    yield f"data: {event}\n\n".encode()
                yield b"data: [DONE]\n\n"

        def upstream(request):
            payload = json.loads(request.content)
            question = payload["messages"][-1]["content"]
            chunks = ("synthetic answer", " completed")
            delay = 5 if "慢" in question else 0.1
            if question == "长对话后继续提问":
                delay = 1
            if question == "查阅本页使用指南":
                chunks = (
                    "### 审阅步骤\n\n- **核",
                    "对匹配**\n- 查看歧义\n\n3. 核对已选来源\n\n"
                    "| 字段 | 含义 |\n| --- | --- |\n| mz | 质量电荷比 |\n\n"
                    "```text\nsource_key=mz\n```\n\n"
                    "> 《特征注释》· 证据与导入\n\n"
                    "[指南链接](https://synthetic.example/guide)\n\n"
                    "![外部图片](https://synthetic.example/illustration.png)\n\n"
                    "<em>原始 HTML 作为文字</em>\n\n"
                    "[普通 HTTP](http://synthetic.example/guide)",
                )
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                stream=SyntheticStream(chunks, delay),
            )

        app.state.ai_client = ChatClient(SyntheticPolicy(), transport=httpx.MockTransport(upstream))
        app.state.workspaces.store.create("已有项目", app.state.workspaces.defaults)
        from scMM.application.trash import SavedItems

        manager = app.state.workspaces
        manager.saved_items = lambda: SavedItems(
            manager.store,
            [StorageRoot("Results", results)],
            active_paths=manager.active_paths,
            trash_root=recycle,
        )
        if volume:
            assert manager.saved_items().trash_root == recycle
            assert projects.stat().st_dev == recycle.stat().st_dev
        uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("SCMM_E2E_PORT", "5117")))


if __name__ == "__main__":
    main()
