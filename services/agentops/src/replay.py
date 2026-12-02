"""Replay helper for a stored run.

    python -m src.replay <run_id> [--trace-dir /data/traces] [--out replay-<run_id>.jsonl]
    python -m src.replay <run_id> --diff <other_run_id> [--trace-dir ...]

Copy mode: copies $TRACE_DIR/<run_id>.jsonl to --out and prints how to re-run the services
with REPLAY_FILE set; libs/common/replay.py then answers every tool/LLM call from the recording
(key = agent, tool, input) instead of calling out.

Diff mode: prints the decision steps (kind == "decision") that differ between two runs, e.g. the
original run and its replay. Steps are aligned by (agent, tool, n-th occurrence).
Exit code: 0 = no differences / copy done, 1 = differences found, 2 = usage / missing file.
"""

import argparse
import os
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from contracts import TraceRecord

from .store import InvalidRunId, check_run_id, read_jsonl


def decision_steps(records: Sequence[TraceRecord]) -> list[TraceRecord]:
    return [r for r in records if r.kind == "decision"]


def _keyed(records: Sequence[TraceRecord]) -> dict[tuple[str, str, int], str]:
    seen: dict[tuple[str, str], int] = {}
    out: dict[tuple[str, str, int], str] = {}
    for r in records:
        k = (r.agent, r.tool or "")
        n = seen.get(k, 0)
        seen[k] = n + 1
        out[(k[0], k[1], n)] = r.output
    return out


def decision_diff(a: Sequence[TraceRecord], b: Sequence[TraceRecord]) -> list[dict[str, Any]]:
    """Differences between the decision steps of run a and run b."""
    ka, kb = _keyed(decision_steps(a)), _keyed(decision_steps(b))
    diffs: list[dict[str, Any]] = []
    for key in list(ka) + [k for k in kb if k not in ka]:
        agent, tool, n = key
        base = {"agent": agent, "tool": tool, "occurrence": n}
        if key in ka and key in kb:
            if ka[key] != kb[key]:
                diffs.append({**base, "change": "changed", "a": ka[key], "b": kb[key]})
        elif key in ka:
            diffs.append({**base, "change": "only_in_a", "a": ka[key], "b": None})
        else:
            diffs.append({**base, "change": "only_in_b", "a": None, "b": kb[key]})
    return diffs


def format_diff(diffs: Sequence[dict[str, Any]], run_a: str, run_b: str) -> str:
    if not diffs:
        return f"No decision differences between {run_a} and {run_b}."
    lines = [f"{len(diffs)} decision difference(s) between {run_a} (a) and {run_b} (b):"]
    for d in diffs:
        lines.append(f"- [{d['change']}] {d['agent']} / {d['tool'] or '-'} #{d['occurrence']}")
        if d["a"] is not None:
            lines.append(f"    a: {d['a'][:300]}")
        if d["b"] is not None:
            lines.append(f"    b: {d['b'][:300]}")
    return "\n".join(lines)


def replay_instructions(out: Path) -> str:
    p = out.resolve()
    return "\n".join(
        [
            f"Recorded run copied to {p}",
            "Re-run with recorded tool/LLM outputs by starting the services with:",
            f"  REPLAY_FILE={p} TRACE_SINK=stdout uvicorn src.main:app --port 8000",
            "  (Kubernetes: copy the file into the pod/volume and",
            f"   kubectl -n idea-validator set env deploy/<service> REPLAY_FILE={p})",
            "then submit the same idea + profile again and compare the new run with:",
            "  python -m src.replay <original_run_id> --diff <new_run_id>",
        ]
    )


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.replay", description="Replay or diff a run")
    ap.add_argument("run_id")
    ap.add_argument("--trace-dir", default=os.environ.get("TRACE_DIR", "/data/traces"))
    ap.add_argument("--out", default=None, help="copy destination (default replay-<run_id>.jsonl)")
    ap.add_argument("--diff", default=None, metavar="OTHER_RUN_ID")
    args = ap.parse_args(argv)

    trace_dir = Path(args.trace_dir)
    try:
        src = trace_dir / f"{check_run_id(args.run_id)}.jsonl"
        other = trace_dir / f"{check_run_id(args.diff)}.jsonl" if args.diff else None
    except InvalidRunId as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if not src.is_file():
        print(f"error: no trace file {src}", file=sys.stderr)
        return 2

    if other is None or args.out:
        out = Path(args.out or f"replay-{args.run_id}.jsonl")
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, out)
        print(replay_instructions(out))

    if other is not None:
        if not other.is_file():
            print(f"error: no trace file {other}", file=sys.stderr)
            return 2
        diffs = decision_diff(read_jsonl(src), read_jsonl(other))
        print(format_diff(diffs, args.run_id, args.diff))
        return 1 if diffs else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
