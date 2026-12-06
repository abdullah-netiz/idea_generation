"""Sentence embeddings (BAAI/bge-small-en-v1.5, 384-dim, L2-normalised).

The model is loaded once (in the app lifespan, in a worker thread). Until then `ready` is False
and /ready reports not_ready. The image downloads the weights at build time into
/app/models-cache (HF_HOME / SENTENCE_TRANSFORMERS_HOME), so pods need no internet.
"""

import logging
import threading
from typing import Any, Literal, Protocol

import numpy as np
from common.config import load_config

log = logging.getLogger(__name__)

Kind = Literal["query", "passage"]


class EmbedderLike(Protocol):
    name: str
    dim: int

    def encode(self, texts: list[str], kind: Kind = "passage") -> np.ndarray: ...


def embedding_config() -> dict[str, Any]:
    try:
        return dict(load_config("models").get("embeddings", {}))
    except FileNotFoundError:
        return {}


class Embedder:
    def __init__(
        self,
        name: str | None = None,
        query_prefix: str | None = None,
        dim: int | None = None,
        batch_size: int = 64,
    ) -> None:
        cfg = embedding_config()
        self.name: str = name or cfg.get("name", "BAAI/bge-small-en-v1.5")
        self.query_prefix: str = (
            query_prefix if query_prefix is not None else cfg.get("query_prefix", "")
        )
        self.dim: int = int(dim or cfg.get("dim", 384))
        self.batch_size = batch_size
        self._model: Any = None
        self._lock = threading.Lock()

    @property
    def ready(self) -> bool:
        return self._model is not None

    def load(self) -> None:
        with self._lock:
            if self._model is not None:
                return
            from sentence_transformers import SentenceTransformer  # heavy import, lazy

            log.info("loading embedding model %s", self.name)
            self._model = SentenceTransformer(self.name, device="cpu")
            dim = self._model.get_sentence_embedding_dimension()
            if dim and int(dim) != self.dim:
                log.warning("embedding dim %s != configured %s", dim, self.dim)
                self.dim = int(dim)
            log.info("embedding model loaded (dim=%d)", self.dim)

    def encode(self, texts: list[str], kind: Kind = "passage") -> np.ndarray:
        if self._model is None:
            raise RuntimeError("embedding model not loaded")
        inputs = [self.query_prefix + t for t in texts] if kind == "query" else list(texts)
        with self._lock:
            vecs = self._model.encode(
                inputs,
                batch_size=self.batch_size,
                normalize_embeddings=True,
                convert_to_numpy=True,
                show_progress_bar=False,
            )
        return np.asarray(vecs, dtype=np.float32)
