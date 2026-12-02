import os

# Unit tests never post traces or index updates over the network.
os.environ.setdefault("TRACE_SINK", "stdout")
os.environ["TRACES_INDEX_ENABLED"] = "0"
os.environ["DASHBOARD_SCRAPE_TOOLS"] = "0"

import json  # noqa: E402
from datetime import UTC, datetime, timedelta  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402

from contracts import TraceRecord  # noqa: E402

T0 = datetime(2026, 11, 1, 12, 0, 0, tzinfo=UTC)


@pytest.fixture
def trace_dir(tmp_path, monkeypatch) -> Path:
    d = tmp_path / "data" / "traces"
    monkeypatch.setenv("TRACE_DIR", str(d))
    return d


@pytest.fixture
def client(trace_dir):
    from fastapi.testclient import TestClient

    from src.main import app

    return TestClient(app)


@pytest.fixture
def make_record():
    """Factory: make_record(run_id, step_id, **fields) -> TraceRecord (ts = T0 + step_id s)."""

    def _make(run_id: str, step_id: int, **kw) -> TraceRecord:
        data = {
            "run_id": run_id,
            "step_id": step_id,
            "agent": "orchestrator",
            "kind": "tool_call",
            "ts": T0 + timedelta(seconds=step_id),
        }
        data.update(kw)
        return TraceRecord.model_validate(data)

    return _make


def verdict_output(label: str) -> str:
    return json.dumps({"verdict": label})


@pytest.fixture
def verdict_json():
    return verdict_output
