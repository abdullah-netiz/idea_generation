"""Where M13 keeps its files and which optional behaviours are switched on (env vars).

    TRACE_DIR              /data/traces (PVC "traces"); one <run_id>.jsonl per run
    $TRACE_DIR/../registry  registry snapshots, one <rubric_set_version>.json each
    $TRACE_DIR/../drift     drift reports, <timestamp>.json + <timestamp>.md
    GIT_SHA                baked into the image at build time (--build-arg GIT_SHA=...)
    TRACES_INDEX_ENABLED   "1" (default): PUT profile /traces-index/{run_id} after each POST /trace
    DASHBOARD_SCRAPE_TOOLS "1" (default): read injections_blocked_total from tools /metrics
"""

import os
from pathlib import Path

_FALSE = {"0", "false", "no", "off"}


def trace_dir() -> Path:
    return Path(os.environ.get("TRACE_DIR", "/data/traces"))


def data_root() -> Path:
    return trace_dir().parent


def registry_dir() -> Path:
    return data_root() / "registry"


def drift_dir() -> Path:
    return data_root() / "drift"


def git_sha() -> str:
    return os.environ.get("GIT_SHA", "unknown")


def _flag(name: str, default: str = "1") -> bool:
    return os.environ.get(name, default).strip().lower() not in _FALSE


def traces_index_enabled() -> bool:
    return _flag("TRACES_INDEX_ENABLED")


def scrape_tools_enabled() -> bool:
    return _flag("DASHBOARD_SCRAPE_TOOLS")


def int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default
