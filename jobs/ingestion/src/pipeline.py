"""Ingestion pipeline: raw JSONL -> normalise -> dedupe -> chunk -> embed -> upsert.

Idempotency
-----------
* A file whose sha256 is already in ingestion_files is skipped entirely.
* A changed file is re-read, but cards whose content_hash is unchanged are skipped, so a second
  run over the same data adds 0 cards and updates 0 cards.
* index_version (kb_meta) is bumped only when something was added, updated or merged, so the
  kb search cache stays valid when nothing changed.
"""

import hashlib
import json
import logging
import uuid
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from .chunk import Chunk, chunk_card
from .dedupe import EMBEDDING_THRESHOLD, Deduper
from .embed_client import EmbedderLike
from .normalise import DropItem, NormalCard, normalise
from .store import Store

log = logging.getLogger(__name__)


@dataclass
class RunStats:
    run_id: str = ""
    files_seen: int = 0
    files_skipped: int = 0
    items: int = 0
    added: int = 0
    updated: int = 0
    unchanged: int = 0
    merged: int = 0
    dropped: int = 0
    errors: int = 0
    drop_reasons: Counter[str] = field(default_factory=Counter)
    index_version: str | None = None

    def counts(self) -> dict[str, int]:
        return {
            "added": self.added,
            "updated": self.updated,
            "dropped": self.dropped,
            "errors": self.errors,
        }

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["drop_reasons"] = dict(self.drop_reasons)
        return d


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 16), b""):
            h.update(block)
    return h.hexdigest()


def date_from_filename(path: Path) -> date | None:
    try:
        return date.fromisoformat(path.stem[:10])
    except ValueError:
        return None


def discover_files(data_dir: Path, source: str | None = None) -> list[Path]:
    raw = data_dir / "raw"
    if not raw.is_dir():
        return []
    dirs = [raw / source] if source else sorted(p for p in raw.iterdir() if p.is_dir())
    files: list[Path] = []
    for d in dirs:
        if d.is_dir():
            files.extend(sorted(d.glob("*.jsonl")))
    return files


class Ingestor:
    def __init__(
        self,
        store: Store,
        embedder: EmbedderLike,
        *,
        embedding_threshold: float = EMBEDDING_THRESHOLD,
        clock: Any = None,
    ) -> None:
        self.store = store
        self.embedder = embedder
        self.embedding_threshold = embedding_threshold
        self.clock = clock or (lambda: datetime.now(UTC))

    async def run(self, files: Sequence[Path], source: str | None = None) -> RunStats:
        now = self.clock()
        stats = RunStats(run_id=f"ingest-{now:%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:6]}")
        self.store.start_run(stats.run_id, source)
        deduper = Deduper(self.store.dedupe_index())
        for path in files:
            stats.files_seen += 1
            sha = sha256_file(path)
            if self.store.file_processed(str(path), sha):
                stats.files_skipped += 1
                continue
            try:
                with self.store.transaction():
                    await self._ingest_file(path, sha, deduper, stats)
            except Exception:
                stats.errors += 1
                log.exception("ingesting %s failed; its transaction was rolled back", path)
        if stats.added or stats.updated or stats.merged:
            stats.index_version = self.clock().strftime("%Y%m%dT%H%M%S.%fZ")
            self.store.set_index_version(stats.index_version)
        self.store.finish_run(stats.run_id, stats.counts())
        log.info("ingestion finished: %s", json.dumps(stats.as_dict()))
        return stats

    def _read(self, path: Path, stats: RunStats) -> list[NormalCard]:
        fetched_at = date_from_filename(path) or self.clock().date()
        cards: dict[str, NormalCard] = {}
        with path.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                stats.items += 1
                try:
                    raw = json.loads(line)
                    card = normalise(raw, fetched_at)
                except DropItem as d:
                    stats.dropped += 1
                    stats.drop_reasons[d.reason] += 1
                    continue
                except (json.JSONDecodeError, TypeError, AttributeError):
                    stats.dropped += 1
                    stats.drop_reasons["invalid_json"] += 1
                    continue
                if card.id in cards:  # same canonical URL twice in one file: keep the first
                    stats.drop_reasons["duplicate_in_file"] += 1
                    continue
                cards[card.id] = card
        return list(cards.values())

    async def _ingest_file(self, path: Path, sha: str, deduper: Deduper, stats: RunStats) -> None:
        cards = self._read(path, stats)
        existing = self.store.existing_cards([c.id for c in cards])
        merges: list[tuple[str, NormalCard]] = []
        candidates: list[tuple[NormalCard, bool]] = []  # (card, is_new)

        for card in cards:
            if card.id in existing:
                old_hash, old_source = existing[card.id]
                if old_source != card.source:
                    merges.append((card.id, card))  # same URL seen on another platform
                elif old_hash == card.content_hash():
                    stats.unchanged += 1
                else:
                    candidates.append((card, False))
                continue
            if card.kind == "body":
                dup = deduper.find(card.id, card.name, card.summary)
                if dup is not None:
                    merges.append((dup, card))
                    continue
                deduper.add(card.id, card.name, card.summary)
            candidates.append((card, True))

        chunks: dict[str, list[Chunk]] = {c.id: chunk_card(c) for c, _ in candidates}
        flat = [ch for c, _ in candidates for ch in chunks[c.id]]
        vectors = await self.embedder.embed_passages([ch.text for ch in flat]) if flat else []
        by_chunk = {ch.chunk_id: v for ch, v in zip(flat, vectors, strict=True)}

        for card, is_new in candidates:
            card_chunks = chunks[card.id]
            card_vecs = [by_chunk[ch.chunk_id] for ch in card_chunks]
            if is_new and card.kind == "body" and card_vecs:
                near = self.store.nearest_body_card(card_vecs[0], card.id)
                if near is not None and near[1] > self.embedding_threshold:
                    deduper.remove(card.id)
                    merges.append((near[0], card))
                    continue
            outcome = self.store.upsert_card(card, card.content_hash())
            if outcome == "added":
                stats.added += 1
            else:
                stats.updated += 1
            self.store.upsert_chunks(card.id, card_chunks, card_vecs)
            self.store.add_card_source(card.id, card.source, card.url, card.fetched_at)
            if card.parent_url:
                self.store.add_card_source(card.id, card.source, card.parent_url, card.fetched_at)

        for target_id, merged_card in merges:
            if self.store.add_card_source(
                target_id, merged_card.source, merged_card.url, merged_card.fetched_at
            ):
                stats.merged += 1

        self.store.mark_file(str(path), sha)
