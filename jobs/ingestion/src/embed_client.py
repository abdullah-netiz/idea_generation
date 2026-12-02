"""Passage embeddings from the kb service (POST /embed), in batches of 64.

Ingestion does not load torch: the kb pod owns the model, so cards and queries are embedded by
exactly the same weights.
"""

from collections.abc import Sequence
from typing import Protocol

from common.http import ServiceClient
from common.settings import get_settings

BATCH_SIZE = 64


class EmbedderLike(Protocol):
    async def embed_passages(self, texts: Sequence[str]) -> list[list[float]]: ...


class KBEmbedClient:
    def __init__(
        self, client: ServiceClient | None = None, batch_size: int = BATCH_SIZE
    ) -> None:
        self.client = client or ServiceClient(get_settings().kb_url, name="kb", timeout=120)
        self.batch_size = batch_size
        self.model: str | None = None
        self.dim: int | None = None

    async def embed_passages(self, texts: Sequence[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            batch = list(texts[start : start + self.batch_size])
            resp = await self.client.post_json("/embed", {"texts": batch, "kind": "passage"})
            got = resp["vectors"]
            if len(got) != len(batch):
                raise RuntimeError(f"kb /embed returned {len(got)} vectors for {len(batch)} texts")
            self.model, self.dim = resp.get("model"), resp.get("dim")
            vectors.extend([float(x) for x in v] for v in got)
        return vectors

    async def aclose(self) -> None:
        await self.client.aclose()
