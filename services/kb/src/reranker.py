"""Cross-encoder reranker (cross-encoder/ms-marco-MiniLM-L-6-v2), loaded once like the embedder."""

import logging
import threading
from typing import Any, Protocol

from common.config import load_config

log = logging.getLogger(__name__)


class RerankerLike(Protocol):
    def score(self, query: str, texts: list[str]) -> list[float]: ...


class Reranker:
    def __init__(self, name: str | None = None, max_length: int = 512) -> None:
        if name is None:
            try:
                name = load_config("models").get("reranker", {}).get("name")
            except FileNotFoundError:
                name = None
        self.name: str = name or "cross-encoder/ms-marco-MiniLM-L-6-v2"
        self.max_length = max_length
        self._model: Any = None
        self._lock = threading.Lock()

    @property
    def ready(self) -> bool:
        return self._model is not None

    def load(self) -> None:
        with self._lock:
            if self._model is not None:
                return
            from sentence_transformers import CrossEncoder  # heavy import, lazy

            log.info("loading reranker %s", self.name)
            self._model = CrossEncoder(self.name, max_length=self.max_length, device="cpu")
            log.info("reranker loaded")

    def score(self, query: str, texts: list[str]) -> list[float]:
        if self._model is None:
            raise RuntimeError("reranker not loaded")
        if not texts:
            return []
        with self._lock:
            scores = self._model.predict(
                [(query, t) for t in texts], batch_size=32, show_progress_bar=False
            )
        return [float(s) for s in scores]
