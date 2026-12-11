"""Run clustering refits with an isolated RNG and a bounded worker lifetime."""
# ruff: noqa: RUF001

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from .job_runner import JobRunner

_SLOT = BoundedSemaphore(1)


def refit(
    values, cells, method, fit, parameter, candidates, repeats, seed, view, *, project_root=None
):
    if not _SLOT.acquire(blocking=False):
        raise ValueError("已有聚类评估任务正在计算。")
    try:
        with TemporaryDirectory(prefix="scmm-cluster-qc-") as directory:
            root = Path(directory)
            np.save(root / "input.npy", values, allow_pickle=False)
            cells[["observation_id", "cluster"]].to_csv(root / "cells.csv", index=False)
            (root / "options.json").write_text(
                json.dumps([method, fit, parameter, candidates, repeats, seed, view]),
                encoding="utf-8",
            )
            env = {"SCMM_PROJECT_ROOT": str(project_root)} if project_root else None
            process = JobRunner.start(
                "scMM.application.cluster_diagnostics_job",
                root,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                environment=env,
                encoding="utf-8",
                errors="replace",
            )
            try:
                try:
                    _, stderr = process.communicate(timeout=90)
                except subprocess.TimeoutExpired as exc:
                    if not JobRunner.stop(process):
                        raise RuntimeError("聚类评估子进程无法停止。") from exc
                    raise ValueError("聚类评估超过 90 秒计算上限。") from exc
                except BaseException:
                    JobRunner.stop(process)
                    raise
                if process.returncode:
                    raise ValueError(
                        "聚类评估未完成：" + stderr.strip().splitlines()[-1][-300:]
                        if stderr.strip()
                        else "聚类评估未完成。"
                    )
            finally:
                for stream in (process.stdout, process.stderr):
                    if stream is not None:
                        stream.close()
            output = json.loads((root / "output.json").read_text(encoding="utf-8"))
            return go.Figure(output["figure"]), output["tables"]
    finally:
        _SLOT.release()


def _main(root):
    from scMM.analysis.visual_diagnostics import _cluster_refits

    values = np.load(root / "input.npy", allow_pickle=False)
    cells = pd.read_csv(root / "cells.csv", dtype=str, keep_default_na=False)
    options = json.loads((root / "options.json").read_text(encoding="utf-8"))
    figure, tables = _cluster_refits(values, cells, *options)
    (root / "output.json").write_text(
        json.dumps({"figure": json.loads(figure.to_json()), "tables": tables}, allow_nan=False),
        encoding="utf-8",
    )


if __name__ == "__main__":
    _main(Path(sys.argv[1]))
