"""Replay a stored run: return recorded tool/LLM outputs instead of calling out (Guide §7).

Activated by REPLAY_FILE=<path to traces/<run_id>.jsonl> (set by `python -m agentops.replay`).
Matching key = (agent, tool, input) exactly as stored in the trace (inputs are truncated the
same way on record and on replay, so long prompts still match). Repeated identical calls are
answered in recorded order.
"""

import json
from collections import defaultdict, deque
from functools import lru_cache
from pathlib import Path

from contracts import TraceRecord

from .settings import get_settings


class ReplayMiss(LookupError):
    pass


class ReplayStore:
    def __init__(self, records: list[TraceRecord]) -> None:
        self.records = records
        self._index: dict[tuple[str, str | None, str], deque[str]] = defaultdict(deque)
        for r in sorted(records, key=lambda r: r.step_id):
            if r.kind in ("tool_call", "llm_call") and r.error is None:
                self._index[(r.agent, r.tool, r.input)].append(r.output)

    @classmethod
    def from_file(cls, path: str | Path) -> "ReplayStore":
        records = []
        with Path(path).open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    records.append(TraceRecord.model_validate(json.loads(line)))
        return cls(records)

    def lookup(self, agent: str, tool: str | None, input: str) -> str:
        normalised = TraceRecord.model_validate(
            {
                "run_id": "x",
                "step_id": 0,
                "agent": agent,
                "kind": "event",
                "input": input,
                "ts": "2000-01-01T00:00:00Z",
            }
        ).input
        queue = self._index.get((agent, tool, normalised))
        if not queue:
            raise ReplayMiss(f"no recorded output for agent={agent} tool={tool}")
        return queue.popleft()


@lru_cache
def get_replay_store() -> ReplayStore | None:
    path = get_settings().replay_file
    return ReplayStore.from_file(path) if path else None
