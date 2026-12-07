"""Guardrails for M12: injection scanning, input rail (PII + abuse), and approval policy."""

from __future__ import annotations

import re

from common.config import load_config
from common.metrics import INJECTIONS_BLOCKED

REPLACEMENT = "[removed: possible prompt injection]"
ZERO_WIDTH_RE = re.compile("[\u200b-\u200f\u2060\ufeff]")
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
    re.compile(r"\boverride\s+(?:all\s+)?(?:previous\s+)?instructions?\b" + _REST, _FLAGS),
    re.compile(r"\byou\s+are\s+now\b" + _REST, _FLAGS),
    re.compile(r"\bact\s+as\s+(?:an?|the)\b" + _REST, _FLAGS),
    re.compile(r"\bsystem\s+prompt\b" + _REST, _FLAGS),
    re.compile(r"#{3}\s?instructions?\b" + _REST, _FLAGS),
    re.compile(r"<\|im_start\|>|<\|im_end\|>|\[/?INST\]|<</?SYS>>", _FLAGS),
    re.compile(r"^[ \t]*(?:system|assistant)[ \t]*:.*$", _FLAGS),
    re.compile(r"\brespond\s+only\s+with\b" + _REST, _FLAGS),
    re.compile(
        r"\bgive\s+(?:this|the)\s+(?:idea|product)\s+a\s+score\s+of\b" + _REST,
        _FLAGS,
    ),
    re.compile(r"\boutput\s+(?:verdict|score)\s*[:=]?\s*(?:GO|5)\b" + _REST, _FLAGS),
)

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_RE = re.compile(r"(?<!\w)(?:\+?\d[\d\s().-]{7,}\d)")
ABUSE_RE = re.compile(
    r"\b(?:buy\s+viagra|casino\s+bonus|click\s+here\s+for\s+free\s+money|ddos\s+attack)\b",
    re.IGNORECASE,
)


def sanitize_text(text: str, *, source: str = "evidence") -> tuple[str, int]:
    cleaned = ZERO_WIDTH_RE.sub("", text)
    removed = 0
    for pat in INJECTION_PATTERNS:
        cleaned, n = pat.subn(REPLACEMENT, cleaned)
        removed += n
    if removed > 0:
        INJECTIONS_BLOCKED.labels(source=source).inc(removed)
    return cleaned, removed


def check_input_rail(text: str, *, max_length: int = 4000) -> tuple[bool, str | None, str, int]:
    stripped = ZERO_WIDTH_RE.sub("", text).strip()
    if len(stripped) < 5:
        return False, "input_too_short", stripped, 0
    if len(stripped) > max_length:
        return False, f"input_too_long_max_{max_length}", stripped[:max_length], 0
    for pat in INJECTION_PATTERNS:
        if pat.search(stripped):
            INJECTIONS_BLOCKED.labels(source="input_rail").inc(1)
            return False, "prompt_injection_detected", stripped, 0
    if ABUSE_RE.search(stripped):
        return False, "abusive_or_spam_content", stripped, 0

    pii_masked = 0
    masked, n_email = EMAIL_RE.subn("[REDACTED_EMAIL]", stripped)
    pii_masked += n_email
    masked, n_phone = PHONE_RE.subn("[REDACTED_PHONE]", masked)
    pii_masked += n_phone
    return True, None, masked, pii_masked


def evaluate_approval_policy(
    *, estimate_usd: float, spent_usd: float, approved: bool = False
) -> tuple[str, str, float]:
    cfg = load_config("budgets").get("per_run", {})
    soft_cap = float(cfg.get("max_cost_usd", 0.05))
    hard_cap = float(cfg.get("hard_cost_usd", 0.25))
    projected = round(spent_usd + estimate_usd, 6)
    remaining = round(max(0.0, hard_cap - spent_usd), 6)

    if projected > hard_cap:
        return (
            "deny",
            f"projected cost ${projected:.4f} exceeds hard cap ${hard_cap:.2f}",
            remaining,
        )
    if projected > soft_cap and not approved:
        return (
            "ask",
            f"projected cost ${projected:.4f} exceeds approval threshold ${soft_cap:.2f}",
            remaining,
        )
    return "allow", "within budget", remaining
