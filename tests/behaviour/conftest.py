"""Fixtures for behaviour tests (see README.md)."""

import os

# Traces go to stdout only; must be set before common.settings is first used.
os.environ.setdefault("TRACE_SINK", "stdout")

import pytest  # noqa: E402

from behaviour_harness import (  # noqa: E402
    FakeTools,
    install_replay_store,
    load_records,
    load_recordings,
)


@pytest.fixture
def recordings():
    """recordings("name", ...) -> ReplayStore built from tests/behaviour/recordings/*.jsonl."""
    return load_recordings


@pytest.fixture
def recorded_traces():
    """recorded_traces("name") -> list[TraceRecord] (to assert on what a run did)."""
    return load_records


@pytest.fixture
def replay(monkeypatch):
    """replay("name") installs that recording as the replay store and returns it."""

    def _install(*names: str):
        store = load_recordings(*names)
        install_replay_store(monkeypatch, store)
        return store

    return _install


@pytest.fixture
def fake_tools() -> FakeTools:
    return FakeTools()
