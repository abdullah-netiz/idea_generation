"""CLI: python -m src.cli run --source <hn|github|yc|producthunt|reddit|devto|all>
[--since YYYY-MM-DD] [--limit N] [--query TEXT] [--data-dir /data]

Exit code 0 when at least one source succeeded or fetched items before failing (a partial
run: the items are written and the error is reported in its result line), 1 only when every
source failed without fetching anything. A partial run must not exit 1: Kubernetes would
retry the whole Job and repeat every request that already succeeded.
"""

import argparse
import asyncio
import json
import logging
import sys
from dataclasses import asdict
from datetime import date
from pathlib import Path

from common.logging import setup_logging
from common.tracing import drain_background_traces

from .runner import RunResult, run
from .sources import SOURCE_CLASSES


def exit_code(results: list[RunResult]) -> int:
    """0 if any source succeeded or fetched something before failing, else 1."""
    return 0 if any(r.errors == 0 or r.fetched > 0 for r in results) else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m src.cli", description="M4 scouts")
    sub = p.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run", help="fetch raw items and write JSONL")
    r.add_argument("--source", default="all", choices=[*SOURCE_CLASSES, "all"])
    r.add_argument("--since", type=date.fromisoformat, default=None)
    r.add_argument("--limit", type=int, default=None, help="max items per source")
    r.add_argument("--query", default=None)
    r.add_argument("--data-dir", type=Path, default=None)
    r.add_argument("--run-id", default=None)
    return p


async def _main(args: argparse.Namespace) -> int:
    results = await run(
        args.source,
        since=args.since,
        query=args.query,
        limit=args.limit,
        run_id=args.run_id,
        root=args.data_dir,
    )
    for res in results:
        print(json.dumps(asdict(res)), flush=True)
    await drain_background_traces()
    return exit_code(results)


def main(argv: list[str] | None = None) -> int:
    setup_logging("scouts")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    args = build_parser().parse_args(argv)
    return asyncio.run(_main(args))


if __name__ == "__main__":
    sys.exit(main())
