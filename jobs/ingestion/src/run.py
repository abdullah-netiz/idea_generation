"""CLI: python -m src.run [--source hn|github|yc|producthunt|reddit] [--data-dir /data]

Reads $DATA_DIR/raw/<source>/*.jsonl, writes kb-db (cards, card_sources, chunks with
embeddings from kb POST /embed), records ingestion_runs / ingestion_files and bumps
kb_meta.index_version. Prints the run statistics as one JSON line.
"""

import argparse
import asyncio
import json
import logging
import os
import sys
from pathlib import Path

from common.logging import setup_logging

from .embed_client import KBEmbedClient
from .pipeline import Ingestor, discover_files
from .store import PgStore

log = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m src.run", description="M6i ingestion")
    p.add_argument("command", nargs="?", default="run", choices=["run"])
    p.add_argument("--source", default=None, help="raw/<source> directory (default: all)")
    p.add_argument(
        "--data-dir", type=Path, default=Path(os.environ.get("DATA_DIR", "/data"))
    )
    return p


async def _main(args: argparse.Namespace) -> int:
    files = discover_files(args.data_dir, args.source)
    log.info("found %d raw files under %s", len(files), args.data_dir)
    embedder = KBEmbedClient()
    try:
        stats = await Ingestor(PgStore(), embedder).run(files, args.source)
    finally:
        await embedder.aclose()
    print(json.dumps(stats.as_dict()), flush=True)
    return 1 if stats.errors and not (stats.added or stats.updated) else 0


def main(argv: list[str] | None = None) -> int:
    setup_logging("ingestion")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    return asyncio.run(_main(build_parser().parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
