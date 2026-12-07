"""Append-only JSONL trace store: one file per run at $TRACE_DIR/<run_id>.jsonl.

Writes for one run are serialised with an asyncio.Lock per run (one writer process: the
agentops Deployment runs a single replica on a ReadWriteOnce PVC). Run summaries are cached
and recomputed on read whenever the file's size or mtime changed.
"""

import asyncio
import logging
import re
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from contracts import TraceRecord

from . import paths
from .aggregate import epoch_ms, final_verdict, summarise

log = logging.getLogger(__name__)
RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,199}$")


class InvalidRunId(ValueError):
    pass


def check_run_id(run_id: str) -> str:
    """Run ids become file names: allow only [A-Za-z0-9_.-], no '..'."""
    if not RUN_ID_RE.fullmatch(run_id) or ".." in run_id:
        raise InvalidRunId(f"invalid run_id {run_id!r}")
    return run_id


def read_jsonl(path: str | Path) -> list[TraceRecord]:
    """Read a trace file; malformed lines are skipped (logged), records sorted by time."""
    out: list[TraceRecord] = []
    with Path(path).open(encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                out.append(TraceRecord.model_validate_json(line))
            except ValueError as e:  # pydantic.ValidationError is a ValueError
                log.warning("skipping bad trace line %s:%d: %s", path, n, str(e)[:200])
    out.sort(key=lambda r: (epoch_ms(r.ts), r.step_id))
    return out


class TraceStore:
    def __init__(self, trace_dir: str | Path) -> None:
        self.trace_dir = Path(trace_dir)
        self._locks: dict[str, asyncio.Lock] = {}
        self._summaries: dict[str, tuple[int, int, dict[str, Any]]] = {}

    # ---------------- paths ----------------
    def path(self, run_id: str) -> Path:
        return self.trace_dir / f"{check_run_id(run_id)}.jsonl"

    def exists(self, run_id: str) -> bool:
        return self.path(run_id).is_file()

    def _lock(self, run_id: str) -> asyncio.Lock:
        lock = self._locks.get(run_id)
        if lock is None:
            lock = self._locks[run_id] = asyncio.Lock()
        return lock

    # ---------------- write ----------------
    async def append(self, records: Sequence[TraceRecord]) -> list[str]:
        """Append records to their runs' files. Returns the run ids written."""
        by_run: dict[str, list[TraceRecord]] = {}
        for r in records:  # validate every id before writing anything
            check_run_id(r.run_id)
            by_run.setdefault(r.run_id, []).append(r)
        for run_id, recs in by_run.items():
            async with self._lock(run_id):
                await asyncio.to_thread(self._write, run_id, recs)
            self._summaries.pop(run_id, None)
        return list(by_run)

    def _write(self, run_id: str, records: list[TraceRecord]) -> None:
        self.trace_dir.mkdir(parents=True, exist_ok=True)
        data = "".join(r.model_dump_json() + "\n" for r in records)
        with self.path(run_id).open("a", encoding="utf-8") as f:
            f.write(data)
            f.flush()

    # ---------------- read ----------------
    def read(self, run_id: str) -> list[TraceRecord]:
        p = self.path(run_id)
        return read_jsonl(p) if p.is_file() else []

    def summary(self, run_id: str) -> dict[str, Any] | None:
        p = self.path(run_id)
        try:
            st = p.stat()
        except FileNotFoundError:
            return None
        cached = self._summaries.get(run_id)
        if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
            return cached[2]
        summary = summarise(run_id, read_jsonl(p))
        self._summaries[run_id] = (st.st_mtime_ns, st.st_size, summary)
        return summary

    def run_ids(self, limit: int | None = None) -> list[str]:
        """Run ids, most recently written first."""
        if not self.trace_dir.is_dir():
            return []
        files = []
        for p in self.trace_dir.glob("*.jsonl"):
            try:
                files.append((p.stat().st_mtime_ns, p.stem))
            except FileNotFoundError:
                continue
        files.sort(reverse=True)
        ids = [stem for _, stem in files if RUN_ID_RE.fullmatch(stem)]
        return ids[:limit] if limit is not None else ids

    def recent_summaries(self, limit: int = 50) -> list[dict[str, Any]]:
        out = []
        for rid in self.run_ids(limit):
            s = self.summary(rid)
            if s is not None:
                out.append(s)
        return out

    def load_all(self, limit: int | None = None) -> dict[str, list[TraceRecord]]:
        return {rid: self.read(rid) for rid in self.run_ids(limit)}

    def verdict_events(self, limit: int | None = None) -> list[tuple[datetime, str]]:
        """(ts, label) of every run's final verdict (see aggregate.py for the convention)."""
        events = []
        for rid in self.run_ids(limit):
            fv = final_verdict(self.read(rid))
            if fv is not None:
                events.append((fv[1], fv[0]))
        return events


_store: TraceStore | None = None


def get_store() -> TraceStore:
    """Process-wide store for the current TRACE_DIR (re-created if TRACE_DIR changes)."""
    global _store
    d = paths.trace_dir()
    if _store is None or _store.trace_dir != d:
        _store = TraceStore(d)
    return _store
