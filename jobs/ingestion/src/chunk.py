"""Split a card into ~350-token chunks (tokens approximated by whitespace words), 50 overlap."""

from dataclasses import dataclass
from datetime import date

from .normalise import NormalCard, document_text

CHUNK_WORDS = 350
OVERLAP_WORDS = 50


@dataclass(frozen=True)
class Chunk:
    chunk_id: str  # "<card_id>#c<n>" - this is the evidence_id
    card_id: str
    chunk_no: int
    kind: str
    text: str
    source: str
    published_at: date | None
    niche_tags: tuple[str, ...]


def chunk_text(text: str, size: int = CHUNK_WORDS, overlap: int = OVERLAP_WORDS) -> list[str]:
    if overlap >= size:
        raise ValueError("overlap must be smaller than size")
    words = text.split()
    if not words:
        return []
    if len(words) <= size:
        return [" ".join(words)]
    step = size - overlap
    out: list[str] = []
    for start in range(0, len(words), step):
        out.append(" ".join(words[start : start + size]))
        if start + size >= len(words):
            break
    return out


def chunk_card(
    card: NormalCard, size: int = CHUNK_WORDS, overlap: int = OVERLAP_WORDS
) -> list[Chunk]:
    return [
        Chunk(
            chunk_id=f"{card.id}#c{n}",
            card_id=card.id,
            chunk_no=n,
            kind=card.kind,
            text=piece,
            source=card.source,
            published_at=card.published_at,
            niche_tags=tuple(card.niche_tags),
        )
        for n, piece in enumerate(chunk_text(document_text(card), size, overlap))
    ]
