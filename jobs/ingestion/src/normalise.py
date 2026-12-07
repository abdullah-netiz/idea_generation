"""RawItem (dict from scouts JSONL) -> normalised card.

Rules
-----
* URL: `canonical_url()` - https, lower-case host without "www.", no utm_*/ref/fbclid/gclid
  params, no fragment, no trailing slash. Card id = "card_" + sha1(canonical_url)[:8].
* Text: HTML stripped with BeautifulSoup, whitespace collapsed.
* Dropped: "<title>. <body>" shorter than 40 chars, or non-English (share of ASCII letters among
  all letters < 0.9), or no valid URL.
* Kind: launch/product/repo -> card with 'body' chunks. comment/issue/post -> a card of its own
  (its own URL, never merged by name into a product card) with 'complaint' chunks. When the raw
  item has a parent_url (HN story, GitHub repo), the card is linked to that thread by an extra
  card_sources row (same platform, url=parent_url); the platform count is therefore unchanged.
"""

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from bs4 import BeautifulSoup
from contracts import IdeaCard

MIN_TEXT_CHARS = 40
MIN_ASCII_LETTER_RATIO = 0.9
MAX_NAME_CHARS = 120
MAX_SUMMARY_CHARS = 300
MAX_TAGS = 8
TRACKING_PARAMS = {"ref", "ref_src", "referrer", "fbclid", "gclid", "mc_cid", "mc_eid"}
COMPLAINT_KINDS = {"comment", "issue", "post"}
BODY_KINDS = {"launch", "product", "repo"}
VALID_SOURCES = {"hackernews", "github", "yc", "producthunt", "reddit", "devto"}
_SHOW_HN = re.compile(r"^\s*(show|launch)\s+hn\s*:\s*", re.IGNORECASE)
_TAGLINE_SPLIT = re.compile(r"\s+[–—-]\s+")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_SLUG = re.compile(r"[^a-z0-9]+")


class DropItem(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


# ------------------------------------------------------------------ helpers


def canonical_url(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        raise ValueError("empty url")
    if "://" not in raw:
        raw = "https://" + raw
    parts = urlsplit(raw)
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise ValueError(f"unsupported scheme {scheme!r}")
    host = (parts.hostname or "").lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    if not host or "." not in host:
        raise ValueError(f"invalid host in {url!r}")
    port = parts.port
    netloc = host if port in (None, 80, 443) else f"{host}:{port}"
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not (k.lower().startswith("utm_") or k.lower() in TRACKING_PARAMS)
    ]
    path = parts.path.rstrip("/")
    return urlunsplit(("https", netloc, path, urlencode(query), ""))


def card_id_for(canonical: str) -> str:
    return "card_" + hashlib.sha1(canonical.encode("utf-8")).hexdigest()[:8]


def strip_html(text: str | None) -> str:
    if not text:
        return ""
    if "<" in text or "&" in text:
        cleaned = BeautifulSoup(text, "html.parser").get_text(" ")
    else:
        cleaned = text
    return " ".join(cleaned.split())


def is_english(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return False
    ascii_letters = sum(1 for c in letters if c.isascii())
    return ascii_letters / len(letters) >= MIN_ASCII_LETTER_RATIO


def first_sentence(text: str, max_chars: int = MAX_SUMMARY_CHARS) -> str:
    if not text:
        return ""
    sentence = _SENTENCE_END.split(text, maxsplit=1)[0].strip()
    if len(sentence) > max_chars:
        cut = sentence[:max_chars].rsplit(" ", 1)[0]
        sentence = cut.rstrip(",;:") + "..."
    return sentence


def split_title(title: str) -> tuple[str, str | None]:
    """'Show HN: Invoicely - payment reminders' -> ('Invoicely', 'payment reminders')."""
    t = _SHOW_HN.sub("", title).strip()
    parts = _TAGLINE_SPLIT.split(t, maxsplit=1)
    if len(parts) == 2 and 0 < len(parts[0]) <= 60 and parts[1].strip():
        return parts[0].strip(), parts[1].strip()
    return t, None


def slug(tag: str) -> str:
    return _SLUG.sub("-", tag.lower()).strip("-")


def niche_tags_from(extra: dict[str, Any]) -> list[str]:
    tags: list[str] = []
    for key in ("topics", "tags", "industries"):
        for t in extra.get(key) or []:
            if isinstance(t, str):
                tags.append(slug(t))
    sub = extra.get("subreddit")
    if isinstance(sub, str) and sub:
        tags.append(slug(sub))
    seen: dict[str, None] = {}
    for t in tags:
        if t:
            seen.setdefault(t, None)
    return list(seen)[:MAX_TAGS]


def parse_date(value: Any) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


# ------------------------------------------------------------------ card


@dataclass
class NormalCard:
    id: str
    name: str
    summary: str
    source: str
    url: str
    fetched_at: date
    text: str
    kind: str  # chunk kind: "body" | "complaint"
    problem: str | None = None
    customer: str | None = None
    niche_tags: list[str] = field(default_factory=list)
    stage: str = "unknown"
    funding_usd: int | None = None
    published_at: date | None = None
    parent_url: str | None = None
    raw_kind: str = ""
    external_id: str = ""

    def card_fields(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "summary": self.summary,
            "problem": self.problem,
            "customer": self.customer,
            "niche_tags": list(self.niche_tags),
            "stage": self.stage,
            "funding_usd": self.funding_usd,
            "source": self.source,
            "url": self.url,
            "published_at": self.published_at,
            "fetched_at": self.fetched_at,
            "text": self.text,
        }

    def content_hash(self) -> str:
        """sha256 of everything except fetched_at (a re-fetch of the same content is a no-op)."""
        data = {k: v for k, v in self.card_fields().items() if k != "fetched_at"}
        data["kind"] = self.kind
        data["parent_url"] = self.parent_url
        return hashlib.sha256(
            json.dumps(data, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()

    def to_idea_card(self) -> IdeaCard:
        return IdeaCard.model_validate(self.card_fields())

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _stage(source: str, raw_kind: str, extra: dict[str, Any]) -> str:
    if source == "yc":
        stage = extra.get("stage") or "unknown"
        allowed = {"idea", "launched", "seed", "series_a", "later", "unknown"}
        return stage if stage in allowed else "unknown"
    if raw_kind in BODY_KINDS:
        return "launched"
    return "unknown"


def _name_and_summary(raw: dict[str, Any], body: str) -> tuple[str, str]:
    title = strip_html(raw.get("title"))
    extra = raw.get("extra") or {}
    kind = raw.get("kind")
    source = raw.get("source")
    if kind in COMPLAINT_KINDS:
        return title, first_sentence(body) or title
    name, tagline = split_title(title) if source == "hackernews" else (title, None)
    if source == "yc":
        summary = strip_html(extra.get("one_liner")) or first_sentence(body)
    elif source == "producthunt":
        summary = strip_html(extra.get("tagline")) or first_sentence(body)
    else:
        summary = tagline or first_sentence(body)
    return name, summary or name


def normalise(raw: dict[str, Any], fetched_at: date) -> NormalCard:
    """Raises DropItem(reason) for items that must not enter the KB."""
    source = raw.get("source")
    if source not in VALID_SOURCES:
        raise DropItem("unknown_source")
    raw_kind = str(raw.get("kind") or "")
    if raw_kind not in BODY_KINDS | COMPLAINT_KINDS:
        raise DropItem("unknown_kind")
    try:
        url = canonical_url(str(raw.get("url") or ""))
    except ValueError:
        raise DropItem("bad_url") from None

    title = strip_html(raw.get("title"))
    body = strip_html(raw.get("text"))
    combined = f"{title}. {body}" if body else title
    if len(combined.strip()) < MIN_TEXT_CHARS:
        raise DropItem("too_short")
    if not is_english(combined):
        raise DropItem("non_english")

    name, summary = _name_and_summary(raw, body)
    name = (name or summary)[:MAX_NAME_CHARS].strip()
    summary = summary[:MAX_SUMMARY_CHARS].strip()
    extra = raw.get("extra") or {}
    parent = raw.get("parent_url")
    parent_url: str | None = None
    if parent:
        try:
            parent_url = canonical_url(str(parent))
        except ValueError:
            parent_url = None

    card = NormalCard(
        id=card_id_for(url),
        name=name,
        summary=summary,
        source=str(source),
        url=url,
        fetched_at=fetched_at,
        text=body or summary,
        kind="complaint" if raw_kind in COMPLAINT_KINDS else "body",
        niche_tags=niche_tags_from(extra),
        stage=_stage(str(source), raw_kind, extra),
        published_at=parse_date(raw.get("published_at")),
        parent_url=parent_url if parent_url != url else None,
        raw_kind=raw_kind,
        external_id=str(raw.get("external_id") or ""),
    )
    try:
        card.to_idea_card()  # contract check (url, stage, source literals)
    except ValueError as e:
        raise DropItem("invalid_card") from e
    return card


def document_text(card: NormalCard) -> str:
    """Text that gets chunked: same composition as services/kb retrieval.card_document_text."""
    parts = [card.name.strip(), card.summary.strip()]
    if card.problem:
        parts.append(card.problem.strip())
    head = ". ".join(p.rstrip(".") for p in parts if p)
    body = card.text.strip()
    if body and body not in head:
        return f"{head}. {body}" if head else body
    return head
