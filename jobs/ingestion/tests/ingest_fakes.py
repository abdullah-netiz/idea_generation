"""In-memory Store and a deterministic embedder for pipeline tests (no Postgres, no kb)."""

import hashlib
import re
from contextlib import contextmanager
from datetime import date

import numpy as np

from src.dedupe import cosine

_WORD = re.compile(r"[a-z0-9]+")


class FakeEmbedder:
    """Bag of md5-hashed words -> L2-normalised vector."""

    def __init__(self, dim: int = 512) -> None:
        self.dim = dim
        self.calls: list[int] = []

    async def embed_passages(self, texts):
        self.calls.append(len(texts))
        out = []
        for t in texts:
            v = np.zeros(self.dim)
            for w in _WORD.findall(t.lower()):
                v[int(hashlib.md5(w.encode()).hexdigest(), 16) % self.dim] += 1.0
            n = np.linalg.norm(v)
            out.append(list(v / n) if n else list(v))
        return out


class FakeStore:
    def __init__(self) -> None:
        self.cards: dict[str, dict] = {}
        self.hashes: dict[str, str] = {}
        self.chunks: dict[str, list] = {}
        self.vectors: dict[str, list] = {}
        self.sources: set[tuple[str, str, str]] = set()  # (card_id, platform, url)
        self.files: dict[str, str] = {}
        self.runs: dict[str, dict] = {}
        self.meta: dict[str, str] = {}

    @contextmanager
    def transaction(self):
        yield

    def file_processed(self, path, sha256):
        return self.files.get(path) == sha256

    def mark_file(self, path, sha256):
        self.files[path] = sha256

    def existing_cards(self, ids):
        return {i: (self.hashes[i], self.cards[i]["source"]) for i in ids if i in self.cards}

    def dedupe_index(self):
        return [
            (cid, c["name"], c["summary"])
            for cid, c in self.cards.items()
            if any(ch.kind == "body" for ch in self.chunks.get(cid, []))
        ]

    def nearest_body_card(self, vec, exclude_id):
        best = None
        for cid, chunks in self.chunks.items():
            if cid == exclude_id or not chunks or chunks[0].kind != "body":
                continue
            sim = cosine(vec, self.vectors[cid][0])
            if best is None or sim > best[1]:
                best = (cid, sim)
        return best

    def upsert_card(self, card, content_hash):
        outcome = "updated" if card.id in self.cards else "added"
        self.cards[card.id] = card.card_fields()
        self.hashes[card.id] = content_hash
        return outcome

    def upsert_chunks(self, card_id, chunks, vectors):
        self.chunks[card_id] = list(chunks)
        self.vectors[card_id] = [list(v) for v in vectors]

    def add_card_source(self, card_id, platform, url, fetched_at: date):
        key = (card_id, platform, url)
        if any(s[0] == card_id and s[2] == url for s in self.sources):
            return False
        self.sources.add(key)
        return True

    def start_run(self, run_id, source):
        self.runs[run_id] = {"source": source, "finished": False}

    def finish_run(self, run_id, counts):
        self.runs[run_id].update(counts, finished=True)

    def set_index_version(self, value):
        self.meta["index_version"] = value
