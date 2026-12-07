"""Verdict-evaluation metrics (pure, standard library only).

Rows of the confusion matrix = human label, columns = system verdict.
false-GO = human NO-GO judged GO by the system: the most harmful error, reported separately.
"""

from collections.abc import Iterable, Mapping
from typing import Any

LABELS: tuple[str, ...] = ("GO", "PIVOT", "NO-GO", "INSUFFICIENT_EVIDENCE")
Matrix = dict[str, dict[str, int]]

# M9 (services/validators) turns a scorer call that failed or timed out into an abstained
# DimensionScore with model="abstained" and this reason prefix. Such a score says nothing about
# the idea, so an evaluation where many scores failed does not measure the scorer or M11.
SCORER_FAILURE_PREFIX = "Scorer unavailable or timed out"
MAX_SCORER_FAILURE_SHARE = 0.10


def is_scorer_failure(score: Mapping[str, Any]) -> bool:
    reason = str(score.get("reason") or "")
    return score.get("model") == "abstained" and reason.startswith(SCORER_FAILURE_PREFIX)


def scorer_failures(
    rows: Iterable[Mapping[str, Any]], max_share: float = MAX_SCORER_FAILURE_SHARE
) -> dict[str, Any]:
    """Share of dimension scores that are scorer failures, not model judgements."""
    total = failed = 0
    ideas: list[str] = []
    for r in rows:
        n = 0
        for s in r.get("scores") or []:
            total += 1
            if is_scorer_failure(s):
                n += 1
        failed += n
        if n:
            ideas.append(str(r.get("id")))
    share = (failed / total) if total else 0.0
    return {
        "ok": share <= max_share + 1e-9,
        "failed": failed,
        "total": total,
        "share": round(share, 4),
        "max_share": max_share,
        "ideas_affected": len(ideas),
    }


def confusion_matrix(pairs: Iterable[tuple[str, str]]) -> Matrix:
    """pairs of (human, system). Pairs with an unknown label on either side are ignored."""
    m: Matrix = {h: dict.fromkeys(LABELS, 0) for h in LABELS}
    for human, system in pairs:
        if human in m and system in m[human]:
            m[human][system] += 1
    return m


def total(m: Mapping[str, Mapping[str, int]]) -> int:
    return sum(sum(row.values()) for row in m.values())


def accuracy(m: Mapping[str, Mapping[str, int]]) -> float | None:
    n = total(m)
    if n == 0:
        return None
    return sum(m[label][label] for label in LABELS) / n


def per_class(m: Mapping[str, Mapping[str, int]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for label in LABELS:
        tp = m[label][label]
        support = sum(m[label].values())  # human said `label`
        predicted = sum(m[h][label] for h in LABELS)  # system said `label`
        precision = tp / predicted if predicted else None
        recall = tp / support if support else None
        if precision is not None and recall is not None and precision + recall > 0:
            f1: float | None = 2 * precision * recall / (precision + recall)
        else:
            f1 = None
        out[label] = {
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "support": support,
            "predicted": predicted,
        }
    return out


def false_go(pairs: Iterable[tuple[str, str]]) -> dict[str, Any]:
    valid = [(h, s) for h, s in pairs if h in LABELS and s in LABELS]
    human_nogo = sum(1 for h, _ in valid if h == "NO-GO")
    count = sum(1 for h, s in valid if h == "NO-GO" and s == "GO")
    return {
        "count": count,
        "human_nogo": human_nogo,
        "rate": count / human_nogo if human_nogo else None,  # of human NO-GOs
        "rate_overall": count / len(valid) if valid else None,  # of all evaluated ideas
    }


def _pct(v: float | None) -> str:
    return "n/a" if v is None else f"{v:.2f}"


def markdown_matrix(m: Mapping[str, Mapping[str, int]]) -> str:
    head = "| human \\ system | " + " | ".join(LABELS) + " | total |"
    sep = "|---|" + "---:|" * (len(LABELS) + 1)
    rows = [head, sep]
    for h in LABELS:
        cells = " | ".join(str(m[h][s]) for s in LABELS)
        rows.append(f"| **{h}** | {cells} | {sum(m[h].values())} |")
    return "\n".join(rows)


def markdown_report(report: Mapping[str, Any]) -> str:
    fg = report["false_go"]
    lines = [
        f"# Verdict evaluation {report.get('sha', '')}",
        "",
        f"- Target: `{report.get('target', '')}`",
        f"- Ideas evaluated: {report.get('n_evaluated', 0)} of {report.get('n_labelled', 0)} "
        f"labelled ({report.get('n_errors', 0)} errors)",
        f"- Labels used: {report.get('label_sources', {})}",
        f"- **Accuracy: {_pct(report.get('accuracy'))}**",
        f"- **False-GO (human NO-GO -> system GO): {fg['count']} of {fg['human_nogo']} "
        f"(rate {_pct(fg['rate'])})**",
    ]
    if report.get("label_fallback_note"):
        lines.append(f"- Note: {report['label_fallback_note']}")
    lines += ["", "## Confusion matrix", "", markdown_matrix(report["matrix"]), ""]
    lines += [
        "## Per class",
        "",
        "| label | precision | recall | f1 | support |",
        "|---|---:|---:|---:|---:|",
    ]
    for label, v in report["per_class"].items():
        lines.append(
            f"| {label} | {_pct(v['precision'])} | {_pct(v['recall'])} | {_pct(v['f1'])} "
            f"| {v['support']} |"
        )
    b = report.get("behaviour", {})
    if b:
        lines += ["", "## Behaviour checks", ""]
        for name, v in b.items():
            status = "PASS" if v.get("ok") else ("n/a" if v.get("ok") is None else "FAIL")
            detail = {k: x for k, x in v.items() if k != "ok"}
            lines.append(f"- {name}: **{status}** {detail}")
    return "\n".join(lines) + "\n"


def compare(
    current: Mapping[str, Any], baseline: Mapping[str, Any], max_accuracy_drop: float = 0.05
) -> tuple[bool, list[str]]:
    """Gate: fail if accuracy dropped more than `max_accuracy_drop` or false-GO rate rose.

    Also fails when more than MAX_SCORER_FAILURE_SHARE of the current run's dimension scores
    are scorer failures (the run then measures timeouts, not verdict quality), and warns when
    the baseline itself has that problem.
    """
    msgs: list[str] = []
    ok = True
    if current.get("items"):
        sf = scorer_failures(current["items"])
        if not sf["ok"]:
            ok = False
            msgs.append(
                f"FAIL {sf['failed']}/{sf['total']} dimension scores were scorer failures "
                f"({sf['share']:.1%} > {sf['max_share']:.0%}); this run does not measure quality"
            )
        else:
            msgs.append(f"ok   scorer failures {sf['failed']}/{sf['total']}")
    if baseline.get("items"):
        sb = scorer_failures(baseline["items"])
        if not sb["ok"]:
            msgs.append(
                f"WARN baseline has {sb['failed']}/{sb['total']} scorer failures "
                f"({sb['share']:.1%}); replace it with a run that has scores"
            )
    acc_c = current.get("accuracy") or 0.0
    acc_b = baseline.get("accuracy") or 0.0
    fg_c = current.get("false_go_rate") or 0.0
    fg_b = baseline.get("false_go_rate") or 0.0
    if acc_b - acc_c > max_accuracy_drop + 1e-9:
        ok = False
        msgs.append(f"FAIL accuracy dropped {acc_b:.3f} -> {acc_c:.3f} (> {max_accuracy_drop})")
    else:
        msgs.append(f"ok   accuracy {acc_b:.3f} -> {acc_c:.3f}")
    if fg_c > fg_b + 1e-9:
        ok = False
        msgs.append(f"FAIL false-GO rate rose {fg_b:.3f} -> {fg_c:.3f}")
    else:
        msgs.append(f"ok   false-GO rate {fg_b:.3f} -> {fg_c:.3f}")
    return ok, msgs
