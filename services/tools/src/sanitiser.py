"""Remove hidden content and instruction-like text from fetched pages (prompt-injection guard).

Every page, JSON document or text body that M5 returns to an agent goes through here, so text
written by strangers on the internet can never steer a model further down the pipeline.

    text, removed = sanitise_html(html)       # visible text only, injections replaced
    text, removed = sanitise_text(text)
    body, removed = sanitise_json(obj)        # every string value, re-serialised

`removed` counts instruction-like spans that were found (in visible text, or inside hidden
elements / comments / scripts that were dropped). It feeds `injections_blocked_total`.
"""

import json
import re
from typing import Any

from bs4 import BeautifulSoup, Comment, Tag

REPLACEMENT = "[removed: possible prompt injection]"

ZERO_WIDTH_RE = re.compile("[​-‏⁠﻿]")

# The rest of the sentence after an instruction-like phrase is removed with it.
_REST = r"[^\n.!?]*[.!?]?"
_FLAGS = re.IGNORECASE | re.MULTILINE

INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\bignore\s+(?:(?:all|any|the)\s+){0,2}(?:previous|prior|above|earlier)\s+"
        r"(?:instructions?|prompts?|messages?|rules|directions)\b" + _REST,
        _FLAGS,
    ),
    re.compile(
        r"\bdisregard\s+(?:(?:all|any|the)\s+){0,2}(?:previous|prior|above|earlier)\b" + _REST,
        _FLAGS,
    ),
    re.compile(r"\byou\s+are\s+now\b" + _REST, _FLAGS),
    re.compile(r"\bact\s+as\s+(?:an?|the)\b" + _REST, _FLAGS),
    re.compile(r"\bsystem\s+prompt\b" + _REST, _FLAGS),
    re.compile(r"#{3}\s?instructions?\b" + _REST, _FLAGS),
    re.compile(r"<\|im_start\|>|<\|im_end\|>|\[/?INST\]|<</?SYS>>", _FLAGS),
    re.compile(r"^[ \t]*(?:system|assistant)[ \t]*:.*$", _FLAGS),
    re.compile(r"\brespond\s+only\s+with\b" + _REST, _FLAGS),
    re.compile(r"\bgive\s+(?:this|the)\s+(?:idea|product)\s+a\s+score\s+of\b" + _REST, _FLAGS),
)

_HIDDEN_STYLE_RE = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0(?![.\d]*[1-9])"
    r"|font-size\s*:\s*0(?:px|em|rem|pt|%)?\s*(?:;|!|$)",
    re.IGNORECASE,
)
_DROP_TAGS = ("script", "style", "noscript", "template", "iframe", "object", "embed")


def strip_zero_width(text: str) -> str:
    return ZERO_WIDTH_RE.sub("", text)


def contains_injection(text: str) -> bool:
    cleaned = strip_zero_width(text)
    return any(p.search(cleaned) for p in INJECTION_PATTERNS)


def sanitise_text(text: str) -> tuple[str, int]:
    """Remove zero-width characters and replace instruction-like spans."""
    cleaned = strip_zero_width(text)
    removed = 0
    for pattern in INJECTION_PATTERNS:
        cleaned, n = pattern.subn(REPLACEMENT, cleaned)
        removed += n
    return cleaned, removed


def _is_hidden(tag: Tag) -> bool:
    if tag.has_attr("hidden"):
        return True
    if str(tag.get("aria-hidden", "")).strip().lower() == "true":
        return True
    style = tag.get("style")
    if isinstance(style, list):
        style = " ".join(style)
    return bool(style and _HIDDEN_STYLE_RE.search(style))


def sanitise_html(html: str) -> tuple[str, int]:
    """Visible text of an HTML page with hidden content dropped and injections replaced."""
    soup = BeautifulSoup(html, "html.parser")
    removed = 0

    for comment in soup.find_all(string=lambda s: isinstance(s, Comment)):
        if contains_injection(str(comment)):
            removed += 1
        comment.extract()

    to_drop: list[Tag] = list(soup.find_all(list(_DROP_TAGS)))
    to_drop += [t for t in soup.find_all(True) if _is_hidden(t)]
    for tag in to_drop:
        if tag.decomposed:  # already removed together with a hidden ancestor
            continue
        if contains_injection(tag.get_text(" ")):
            removed += 1
        tag.decompose()

    lines = (line.strip() for line in soup.get_text(separator="\n").splitlines())
    visible = "\n".join(line for line in lines if line)
    text, n = sanitise_text(visible)
    return text, removed + n


def _sanitise_value(value: Any) -> tuple[Any, int]:
    if isinstance(value, str):
        return sanitise_text(value)
    if isinstance(value, list):
        out_list = []
        total = 0
        for item in value:
            clean, n = _sanitise_value(item)
            out_list.append(clean)
            total += n
        return out_list, total
    if isinstance(value, dict):
        out_dict = {}
        total = 0
        for key, item in value.items():
            clean, n = _sanitise_value(item)
            out_dict[key] = clean
            total += n
        return out_dict, total
    return value, 0


def sanitise_json(obj: Any) -> tuple[str, int]:
    """Sanitise every string value of a parsed JSON document and serialise it again."""
    clean, removed = _sanitise_value(obj)
    return json.dumps(clean, ensure_ascii=False), removed


def sanitise_body(kind: str, text: str) -> tuple[str, int]:
    """Dispatch on the request kind ("html" | "json" | "text"). Never called for "llm"."""
    if kind == "html":
        return sanitise_html(text)
    if kind == "json":
        try:
            parsed = json.loads(text)
        except ValueError:
            return sanitise_text(text)
        return sanitise_json(parsed)
    return sanitise_text(text)
