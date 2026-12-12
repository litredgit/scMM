"""Process-isolated cell previews; workers never mutate the live UI project."""
# ruff: noqa: RUF001

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from concurrent.futures import Future
from contextlib import suppress
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import psutil

from scMM.plugins._extraction import extraction_kwargs, extraction_registry

from . import mz_lists
from .extraction_spectra import load_profile
from .job_runner import JobRunner
from .parameters import automatic_mz_range
from .preview_cache import (
    file_identity,
    load_detection,
    prepare_shared_targets,
    reusable_preview,
    save_preview,
    signature,
)
from .processing import ProcessingParameters
from .project_batch import FEATURE_RANGE_FIELDS, SHARED_FIELDS, preflight
from .projects import Project, child_path, write_json
from .raw_preview import RawPreviewService
from .storage import StorageCatalog, StorageRoot
from .tasks import utc_now


def initialize_ranges(project, service):
    """Derive automatic ranges on a candidate project before resolving shared features."""
    if not project.manifest.get("auto_ranges") or project.manifest.get("manual_parameters"):
        return
    for sample in project.samples:
        if (
            sample["parameters"] is not None
            or sample.get("auto_mz_range")
            or sample.get("result_only")
        ):
            continue
        summary = service.open(sample["storage"], sample["path"]).summary
        if summary.mz_min is not None and summary.mz_max is not None:
            sample["auto_mz_range"] = automatic_mz_range(summary.mz_min, summary.mz_max)
            sample["range_initialized"] = True
            project.dirty = True


def run_preview(request, state_path, *, worker=False):
    """Read, extract and persist a frozen request in a fresh interpreter."""
    state = {
        "created_at": request["created_at"],
        "pid": os.getpid(),
        "process_created_at": psutil.Process().create_time(),
    }
    stop = state_path.with_name("stop.requested")

    def report(message, status="running"):
        if stop.is_file() and status != "failed":
            raise InterruptedError("预览已停止")
        write_json(state_path, {**state, "status": status, "message": message})

    def check_inputs():
        if any(file_identity(path) != identity for path, identity in request["inputs"].items()):
            raise ValueError("Input changed during preview; reopen the file")

    try:
        report("读取原始数据与检查参数")
        check_inputs()
        project = Project(Path(request["project_folder"]), deepcopy(request["manifest"]))
        catalog = StorageCatalog(StorageRoot(label, Path(path)) for label, path in request["roots"])
        service = RawPreviewService(catalog)
        sample = next(s for s in project.samples if s["id"] == request["sample_id"])
        catalog.resolve_raw_file(sample["storage"], sample["path"])
        parameters = dict(request["parameters"])
        targets = None
        list_digest = None
        strategy = project.manifest["feature_strategy"]
        removed = request.get("excluded", [])
        prepared = request.get("prepared_profile")
        if prepared:
            report("使用已选叠加谱特征")
            _, _, targets, _ = load_profile(Path(prepared), request["prepared_checksum"])
            list_digest = hashlib.sha256(
                json.dumps([request["prepared_checksum"], sorted(removed)]).encode()
            ).hexdigest()
        elif strategy in {"shared", "list"}:
            initialize_ranges(project, service)
            batch = preflight(project, catalog)
            if (
                project.manifest.get("auto_ranges")
                and not project.manifest.get("manual_parameters")
                and sample["parameters"] is None
            ):
                parameters.update({key: batch["parameters"][key] for key in ("mz_min", "mz_max")})
            fields = SHARED_FIELDS if strategy == "shared" else FEATURE_RANGE_FIELDS
            if any(parameters[key] != batch["parameters"][key] for key in fields):
                raise ValueError("共同特征参数已编辑，请先应用为项目默认再预览")
            if strategy == "shared":
                report("建立或复用全项目共同特征")
                targets = prepare_shared_targets(project, batch)
        params = ProcessingParameters(**parameters)
        if strategy == "list" and not prepared:
            target_list = request["mz_list"]
            targets = mz_lists.effective_masses(target_list, params)
            list_digest = target_list["sha256"]
        method_kwargs = extraction_kwargs(
            params.method_plugins, extraction_registry(request.get("extraction_plugins"))
        )
        before = signature(sample["path"], params, list_digest)
        cached = reusable_preview(
            project.folder,
            {**sample, "parameters": parameters},
            [mz for mz in targets if mz not in set(removed)] if removed else targets,
            mz_list=list_digest,
        )
        if cached:
            report("读取已验证的预览缓存")
            detection = load_detection(cached)
            artifact = sample["preview"]["artifact"]
        else:
            report("读取当前样本并完整提取细胞")
            preview = service.open(sample["storage"], sample["path"])
            detection = preview.cell_detection(
                params,
                targets=targets,
                method_kwargs=method_kwargs,
                targeted=list_digest is not None,
                excluded=removed,
            )
            report("写入预览缓存")
            artifact = save_preview(project, sample, preview, params, before, mz_list=list_digest)
        check_inputs()
        metadata = json.loads(
            child_path(project.folder, artifact + "/detection.json").read_text(encoding="utf-8")
        )
        from statistics import median

        widths = [stop - start + 1 for start, stop in detection.window_ranges]
        result = {
            "metrics": {
                "features": metadata["features"],
                "zero_fraction": metadata["zero_fraction"],
                "median_scans": median(widths) if widths else None,
            },
            "detection": detection,
            "artifact": artifact,
            "parameters": params.to_dict(),
            "reused": cached is not None,
            "ranges": {
                s["id"]: {key: s[key] for key in ("auto_mz_range", "range_initialized") if key in s}
                for s in project.samples
            },
        }
        if not worker:
            report("预览计算完成，等待页面接收", "succeeded")
        return result
    except Exception as exc:
        if worker:
            write_json(state_path.with_name("error.json"), {"message": str(exc)})
        elif stop.is_file():
            write_json(state_path, {**state, "status": "stopped", "message": "预览已停止"})
        else:
            report(str(exc), "failed")
        raise


def submit_preview(request):
    """Return a future immediately, with status visible to deployment idle checks.

    Each session allows one job. A fresh process releases raw spectra and native
    library memory on completion; no frontend objects cross the process boundary.
    """
    request = deepcopy(request)
    from .identity import actor

    request["submitted_by"] = (actor.get() or {}).get("id")
    request["created_at"] = utc_now()
    folder = child_path(request["project_folder"], f"processing/preview-jobs/{uuid4().hex}")
    folder.mkdir(parents=True)
    state_path = folder / "state.json"
    write_json(folder / "request.json", request)
    state = {"created_at": request["created_at"], "status": "queued", "message": "等待启动"}
    write_json(state_path, state)
    future = Future()
    process = None
    try:
        with (folder / "worker.log").open("wb") as log:
            process = JobRunner.start(
                "scMM.application.cell_preview", folder / "request.json", stdout=log
            )
        state.update(pid=process.pid, status="running")
        with suppress(psutil.NoSuchProcess):
            state["process_created_at"] = psutil.Process(process.pid).create_time()
        write_json(state_path, state)
        (folder / "start.ready").touch()
    except Exception as exc:
        if process is not None:
            JobRunner.stop(process)
        write_json(state_path, {**state, "status": "failed", "message": str(exc)})
        raise
    future.set_running_or_notify_cancel()
    future.preview_process = process
    future.preview_guard = threading.RLock()

    def finished():
        result, error = None, None
        stopped = folder / "stop.requested"
        try:
            code = process.wait()
            if code:
                diagnostics = folder / "error.json"
                message = (
                    json.loads(diagnostics.read_text(encoding="utf-8")).get("message")
                    if diagnostics.is_file()
                    else None
                )
                raise ValueError(message or "预览子进程未完成。")
            result = json.loads((folder / "result.json").read_text(encoding="utf-8"))
            output = child_path(request["project_folder"], result["artifact"]) / "data.h5ad"
            result["detection"] = load_detection(output)
        except Exception as exc:
            error = exc
        with future.preview_guard:
            if stopped.is_file():
                error = InterruptedError("预览已停止")
                status, message = "stopped", str(error)
            elif error is not None:
                status, message = "failed", str(error)
            else:
                status, message = "succeeded", "预览计算完成，等待页面接收"
            try:
                write_json(state_path, {**state, "status": status, "message": message})
            except OSError as exc:
                error = exc
            if error is not None:
                future.set_exception(error)
            else:
                future.set_result(result)

    threading.Thread(target=finished, daemon=True, name="scmm-preview-wait").start()
    return future, state_path


def stop_preview_job(job):
    future = job["future"]
    guard = getattr(future, "preview_guard", None)
    if guard is None:  # Unstarted jobs have no subprocess or persisted state to protect.
        future.cancel()
        return
    with guard:
        process = future.preview_process
        if future.done() or process.poll() is not None:
            return
        job["state_path"].with_name("stop.requested").touch()
    JobRunner.stop(process)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request", type=Path)
    args = parser.parse_args()
    request = json.loads(args.request.read_text(encoding="utf-8"))
    deadline = time.monotonic() + 15
    while not args.request.with_name("start.ready").is_file():
        if time.monotonic() >= deadline:
            raise TimeoutError("Preview worker was not released by its parent")
        time.sleep(0.02)
    result = run_preview(request, args.request.with_name("state.json"), worker=True)
    result.pop("detection")
    write_json(args.request.with_name("result.json"), result)
