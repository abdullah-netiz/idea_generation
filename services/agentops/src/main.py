"""M13 AgenticOps: traces, cost, budgets, registry, drift and dashboard.

Endpoints (02_SHARED_CONTRACTS):
  POST /trace                 TraceRecord or TraceBatch -> $TRACE_DIR/<run_id>.jsonl
  GET  /runs                  recent runs with summaries
  GET  /runs/{id}/trace       records + tree (by parent_step)
  GET  /runs/{id}/cost        total, per agent, per model
  GET  /runs/{id}/budget      Redis budget usage + limits
  GET  /registry              prompts/ + rubrics/ files with version, sha256, git sha
  POST /registry/snapshot     save the current registry as <rubric_set_version>.json
  GET  /registry/diff         ?from=<version>&to=<version|current>
  POST /drift/compute         kb /stats/coverage + traced verdicts -> drift report
  GET  /drift/latest
  GET  /dashboard             HTML;  GET /dashboard/data  JSON
"""

import asyncio
import contextlib
import logging
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse

from common.app import create_app
from common.budget import Budget
from common.cache import get_redis
from common.http import ServiceClient, ServiceError
from common.settings import get_settings
from contracts import TraceBatch, TraceRecord

from . import aggregate, drift, paths, registry
from .dashboard import dashboard_data, parse_prom_counter
from .dashboard_page import DASHBOARD_HTML
from .metrics import update_gauges
from .store import InvalidRunId, TraceStore, check_run_id, get_store

log = logging.getLogger(__name__)
router = APIRouter()
_background: set[asyncio.Task[Any]] = set()


# ---------------- dependencies ----------------
def store_dep() -> TraceStore:
    return get_store()


def redis_dep() -> Any:
    return get_redis()


def _valid_run_id(run_id: str) -> str:
    try:
        return check_run_id(run_id)
    except InvalidRunId as e:
        raise HTTPException(400, detail={"error": "invalid_run_id", "detail": str(e)}) from e


def _require_run(store: TraceStore, run_id: str) -> None:
    _valid_run_id(run_id)
    if not store.exists(run_id):
        raise HTTPException(404, detail={"error": "not_found", "detail": f"no trace for {run_id}"})


# ---------------- traces-index (best effort) ----------------
async def _put_traces_index(run_id: str, summary: dict[str, Any]) -> None:
    client = ServiceClient(get_settings().profile_url, name="profile", timeout=3, retries=0)
    body = {
        "total_cost": summary["cost_usd"],
        "total_latency_ms": summary["latency_ms"],
        "steps": summary["steps"],
        "status": summary["status"],
    }
    try:
        await client.put_json(f"/traces-index/{run_id}", body)
    except Exception as e:  # the index is a convenience; the JSONL file is the source of truth
        log.debug("traces-index update for %s failed: %r", run_id, e)
    finally:
        await client.aclose()


def _schedule_index(run_id: str, summary: dict[str, Any]) -> None:
    if not paths.traces_index_enabled():
        return
    task = asyncio.create_task(_put_traces_index(run_id, summary))
    _background.add(task)
    task.add_done_callback(_background.discard)


# ---------------- traces ----------------
@router.post("/trace")
async def post_trace(
    body: TraceBatch | TraceRecord, store: TraceStore = Depends(store_dep)
) -> dict[str, Any]:
    records = body.records if isinstance(body, TraceBatch) else [body]
    try:
        run_ids = await store.append(records)
    except InvalidRunId as e:
        raise HTTPException(400, detail={"error": "invalid_run_id", "detail": str(e)}) from e
    for rid in run_ids:
        summary = await asyncio.to_thread(store.summary, rid)
        if summary is not None:
            _schedule_index(rid, summary)
    return {"accepted": len(records), "runs": run_ids}


@router.get("/runs")
async def list_runs(
    limit: int = Query(50, ge=1, le=1000), store: TraceStore = Depends(store_dep)
) -> dict[str, Any]:
    runs = await asyncio.to_thread(store.recent_summaries, limit)
    return {"runs": runs}


@router.get("/runs/{run_id}/trace")
async def run_trace(run_id: str, store: TraceStore = Depends(store_dep)) -> dict[str, Any]:
    _require_run(store, run_id)
    records = await asyncio.to_thread(store.read, run_id)
    return {
        "run_id": run_id,
        "summary": aggregate.summarise(run_id, records),
        "records": [r.model_dump(mode="json") for r in records],
        "tree": aggregate.build_tree(records),
    }


@router.get("/runs/{run_id}/cost")
async def run_cost(run_id: str, store: TraceStore = Depends(store_dep)) -> dict[str, Any]:
    _require_run(store, run_id)
    records = await asyncio.to_thread(store.read, run_id)
    return aggregate.cost_breakdown(run_id, records)


@router.get("/runs/{run_id}/budget")
async def run_budget(run_id: str, redis: Any = Depends(redis_dep)) -> dict[str, Any]:
    _valid_run_id(run_id)
    budget = Budget(redis, run_id)
    try:
        usage = await budget.usage()
    except Exception as e:
        raise HTTPException(
            503, detail={"error": "redis_unavailable", "detail": repr(e)[:300]}
        ) from e
    limits = budget.limits
    soft, hard = float(limits["max_cost_usd"]), float(limits["hard_cost_usd"])
    return {
        "run_id": run_id,
        "usage": usage.as_dict(),
        "limits": limits,
        "over_soft": usage.cost > soft,
        "over_hard": usage.cost > hard,
        "remaining_hard_usd": round(max(0.0, hard - usage.cost), 6),
    }


# ---------------- registry ----------------
def _current_registry() -> dict[str, Any]:
    return registry.snapshot(git_sha=paths.git_sha())


@router.get("/registry")
async def get_registry() -> dict[str, Any]:
    snap = await asyncio.to_thread(_current_registry)
    snap["snapshots"] = registry.list_snapshots(paths.registry_dir())
    return snap


@router.post("/registry/snapshot")
async def save_registry_snapshot() -> dict[str, Any]:
    snap = await asyncio.to_thread(_current_registry)
    path = await asyncio.to_thread(registry.save_snapshot, snap, paths.registry_dir())
    return {
        "saved": str(path),
        "rubric_set_version": snap["rubric_set_version"],
        "git_sha": snap["git_sha"],
        "n_files": snap["n_files"],
    }


def _snapshot_or_404(name: str) -> dict[str, Any]:
    if name == "current":
        return _current_registry()
    snap = registry.load_snapshot(name, paths.registry_dir())
    if snap is None:
        raise HTTPException(
            404, detail={"error": "not_found", "detail": f"no registry snapshot {name!r}"}
        )
    return snap


@router.get("/registry/diff")
async def registry_diff(
    from_: str = Query(..., alias="from"), to: str = Query("current")
) -> dict[str, Any]:
    a = _snapshot_or_404(from_)
    b = _snapshot_or_404(to)
    return registry.diff_snapshots(a, b)


# ---------------- drift ----------------
@router.post("/drift/compute")
async def drift_compute(store: TraceStore = Depends(store_dep)) -> dict[str, Any]:
    kb = ServiceClient(get_settings().kb_url, name="kb", timeout=15)
    try:
        coverage = await kb.get_json("/stats/coverage")
    except ServiceError as e:
        raise HTTPException(502, detail={"error": "kb_unavailable", "detail": str(e)}) from e
    finally:
        await kb.aclose()
    if not isinstance(coverage, dict):
        raise HTTPException(502, detail={"error": "kb_bad_response", "detail": "not an object"})
    previous = drift.load_latest(paths.drift_dir())
    events = await asyncio.to_thread(store.verdict_events)
    report = drift.compute_report(
        coverage,
        previous,
        events,
        datetime.now(UTC),
        recent_days=paths.int_env("DRIFT_RECENT_DAYS", drift.RECENT_DAYS),
        baseline_days=paths.int_env("DRIFT_BASELINE_DAYS", drift.BASELINE_DAYS),
    )
    files = await asyncio.to_thread(drift.save_report, report, paths.drift_dir())
    return {**report, "files": files}


@router.get("/drift/latest")
async def drift_latest() -> dict[str, Any]:
    report = drift.load_latest(paths.drift_dir())
    if report is None:
        raise HTTPException(
            404, detail={"error": "not_found", "detail": "no drift report yet: POST /drift/compute"}
        )
    report["markdown"] = drift.render_markdown(report)
    return report


# ---------------- dashboard ----------------
async def _injections_from_tools() -> float | None:
    if not paths.scrape_tools_enabled():
        return None
    client = ServiceClient(get_settings().tools_url, name="tools", timeout=2, retries=0)
    try:
        resp = await client.request("GET", "/metrics")
        if resp.status_code != 200:
            return None
        return parse_prom_counter(resp.text, "injections_blocked_total")
    except Exception as e:
        log.debug("tools /metrics scrape failed: %r", e)
        return None
    finally:
        await client.aclose()


async def compute_dashboard(store: TraceStore) -> dict[str, Any]:
    runs = await asyncio.to_thread(store.load_all, paths.int_env("DASHBOARD_MAX_RUNS", 500))
    data = dashboard_data(runs, await _injections_from_tools())
    data["computed_at"] = datetime.now(UTC).isoformat()
    update_gauges(data)
    return data


@router.get("/dashboard/data")
async def get_dashboard_data(store: TraceStore = Depends(store_dep)) -> dict[str, Any]:
    return await compute_dashboard(store)


@router.get("/dashboard", response_class=HTMLResponse)
async def get_dashboard() -> HTMLResponse:
    return HTMLResponse(DASHBOARD_HTML)


# ---------------- lifecycle ----------------
async def trace_dir_writable() -> bool:
    def probe() -> bool:
        d = paths.trace_dir()
        d.mkdir(parents=True, exist_ok=True)
        p = d / f".ready-{os.getpid()}"
        p.write_text("ok", encoding="utf-8")
        p.unlink()
        return True

    return await asyncio.to_thread(probe)


async def _refresh_gauges_loop() -> None:
    interval = max(5, paths.int_env("GAUGE_REFRESH_S", 60))
    while True:
        await asyncio.sleep(interval)
        try:
            await compute_dashboard(get_store())
        except Exception as e:  # a failed refresh must not kill the loop
            log.warning("gauge refresh failed: %r", e)


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    with contextlib.suppress(OSError):
        paths.trace_dir().mkdir(parents=True, exist_ok=True)
    task = asyncio.create_task(_refresh_gauges_loop())
    try:
        yield
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        if _background:
            await asyncio.wait(list(_background), timeout=3)


app = create_app("agentops", ready_checks={"trace_dir": trace_dir_writable}, lifespan=lifespan)
app.include_router(router)
