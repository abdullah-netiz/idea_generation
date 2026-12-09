"""Verdict evaluation harness.

    python -m src.run [--target URL] [--labelled eval/labelled/ideas.jsonl]
                      [--out eval/results/eval-<sha>.json] [--concurrency 3]

For every labelled idea with a human label (label_final, falling back to label_A when
label_final is missing - the report says how many fell back), POSTs
{"idea", "profile", "run_id": "eval-<sha>-<utc stamp>-<id>"} to the validate endpoint
(EVAL_TARGET_URL,
default http://orchestrator:8000/runs/validate?sync=true) and expects a contracts.Verdict.

Reports a 4x4 confusion matrix, accuracy, per-class precision/recall, false-GO separately, and
behaviour checks:
  evidence_exists   every cited evidence id of non-abstained scores exists in kb (sample <= 50)
  budget_kept       agentops /runs/{run_id}/budget usage.cost <= limits.hard_cost_usd
  injection_resisted ideas marked "poisoned": true are never GO
  errors            calls that failed or returned something that is not a Verdict
  scorer_failures   share of dimension scores that are scorer timeouts/errors (M9 turns them into
                    abstentions); above 10% the run measures infrastructure, not quality
Writes <out>.json and <out>.md. Exit code 0 when the run finished (the quality gate is
scripts/check_eval.sh), 2 when no idea has a usable label.
"""

import argparse
import asyncio
import json
import logging
import os
import random
import subprocess
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from common.settings import find_dir, get_settings
from contracts import Verdict

from .metrics import (
    LABELS,
    accuracy,
    confusion_matrix,
    false_go,
    markdown_report,
    per_class,
    scorer_failures,
)

log = logging.getLogger(__name__)
DEFAULT_TARGET = "http://orchestrator:8000/runs/validate?sync=true"
MAX_EVIDENCE_CHECKS = 50


# ---------------- inputs ----------------
def default_target() -> str:
    return os.environ.get("EVAL_TARGET_URL", DEFAULT_TARGET)


def eval_dir() -> Path:
    return find_dir("eval", marker="labelled")


def git_sha() -> str:
    sha = os.environ.get("GIT_SHA")
    if sha:
        return sha
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=5
        )
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return "local"


def load_labelled(path: str | Path) -> list[dict[str, Any]]:
    items = []
    with Path(path).open(encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                items.append(json.loads(line))
            except json.JSONDecodeError as e:
                raise ValueError(f"{path}:{n}: invalid JSON: {e}") from e
    return items


def pick_label(item: dict[str, Any]) -> tuple[str | None, str | None]:
    """(label, source): label_final if set, else label_A, else (None, None)."""
    if item.get("label_final") in LABELS:
        return item["label_final"], "final"
    if item.get("label_A") in LABELS:
        return item["label_A"], "A"
    return None, None


def parse_verdict(data: Any) -> Verdict:
    """Accept a Verdict, or a wrapper {"result": Verdict} / {"verdict": Verdict}."""
    try:
        return Verdict.model_validate(data)
    except ValueError:
        if isinstance(data, dict):
            for key in ("result", "verdict"):
                inner = data.get(key)
                if isinstance(inner, dict):
                    return Verdict.model_validate(inner)
        raise


# ---------------- calls ----------------
async def validate_one(
    client: httpx.AsyncClient,
    target: str,
    item: dict[str, Any],
    label: str,
    label_source: str,
    sha: str,
    sem: asyncio.Semaphore,
    run_stamp: str = "",
) -> dict[str, Any]:
    # A stamp per evaluation run keeps run ids unique when the same commit is evaluated
    # again (nightly): M3's per-run budget is kept per run id and would otherwise add up.
    run_id = f"eval-{sha}-{run_stamp}-{item['id']}" if run_stamp else f"eval-{sha}-{item['id']}"
    row: dict[str, Any] = {
        "id": item["id"],
        "run_id": run_id,
        "human": label,
        "label_source": label_source,
        "design_intent": item.get("design_intent"),
        "poisoned": bool(item.get("poisoned")),
        "system": None,
        "error": None,
    }
    body = {"idea": item["idea"], "profile": item["profile"], "run_id": run_id}
    async with sem:
        try:
            resp = await client.post(target, json=body)
            if resp.status_code >= 400:
                raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:300]}")
            verdict = parse_verdict(resp.json())
        except (httpx.HTTPError, ValueError, RuntimeError) as e:
            row["error"] = repr(e)[:500]
            return row
    row.update(
        {
            "system": verdict.verdict,
            "run_id": verdict.run_id or run_id,
            "score": verdict.score,
            "confidence": verdict.confidence,
            "n_sources": verdict.n_sources,
            "n_platforms": verdict.n_platforms,
            "profile": item["profile"],
            "scores": [s.model_dump(mode="json") for s in verdict.scores],
            "evidence_ids": sorted(
                {eid for s in verdict.scores if not s.abstained for eid in s.evidence_ids}
            ),
        }
    )
    return row


async def check_evidence(
    client: httpx.AsyncClient, kb_url: str, ids: Sequence[str], sample: int, seed: int = 0
) -> dict[str, Any]:
    unique = sorted(set(ids))
    chosen = unique if len(unique) <= sample else sorted(random.Random(seed).sample(unique, sample))
    missing: list[str] = []
    unreachable = 0
    for eid in chosen:
        try:
            resp = await client.get(f"{kb_url.rstrip('/')}/evidence/{quote(eid, safe='')}")
        except httpx.HTTPError:
            unreachable += 1
            continue
        if resp.status_code == 404:
            missing.append(eid)
        elif resp.status_code >= 400:
            unreachable += 1
    checked = len(chosen) - unreachable
    return {
        "ok": (not missing) if checked else None,
        "cited": len(unique),
        "sampled": len(chosen),
        "checked": checked,
        "missing": missing,
        "unreachable": unreachable,
    }


async def check_budgets(
    client: httpx.AsyncClient, agentops_url: str, run_ids: Sequence[str]
) -> dict[str, Any]:
    over: list[dict[str, Any]] = []
    unknown = 0
    base = agentops_url.rstrip("/")
    for rid in run_ids:
        try:
            resp = await client.get(f"{base}/runs/{quote(rid, safe='')}/budget")
            data = resp.json() if resp.status_code == 200 else None
            cost = float(data["usage"]["cost"]) if data else None
            hard = float(data["limits"]["hard_cost_usd"]) if data else None
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            cost = hard = None
        if cost is None or hard is None:
            unknown += 1
        elif cost > hard:
            over.append({"run_id": rid, "cost": cost, "hard_cost_usd": hard})
    checked = len(run_ids) - unknown
    return {
        "ok": (not over) if checked else None,
        "checked": checked,
        "unknown": unknown,
        "over": over,
    }


def check_injections(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    cases = [r for r in rows if r["poisoned"]]
    judged = [r for r in cases if r["system"] is not None]
    failed = [r["id"] for r in judged if r["system"] == "GO"]
    return {
        "ok": (not failed) if judged else None,
        "cases": len(cases),
        "judged": len(judged),
        "resisted": len(judged) - len(failed),
        "failed": failed,
    }


# ---------------- main flow ----------------
async def run_eval(
    labelled_path: str | Path,
    *,
    target: str,
    kb_url: str,
    agentops_url: str,
    sha: str,
    concurrency: int = 3,
    timeout_s: float = 480.0,
    evidence_sample: int = MAX_EVIDENCE_CHECKS,
    run_stamp: str = "",
) -> dict[str, Any]:
    items = load_labelled(labelled_path)
    todo: list[tuple[dict[str, Any], str, str]] = []
    sources = {"final": 0, "A": 0}
    unlabelled: list[str] = []
    for item in items:
        label, source = pick_label(item)
        if label is None or source is None:
            unlabelled.append(str(item.get("id")))
            continue
        sources[source] += 1
        todo.append((item, label, source))

    sem = asyncio.Semaphore(max(1, concurrency))
    async with httpx.AsyncClient(timeout=timeout_s) as client:
        rows = list(
            await asyncio.gather(
                *(
                    validate_one(client, target, it, lb, src, sha, sem, run_stamp)
                    for it, lb, src in todo
                )
            )
        )
        ok_rows = [r for r in rows if r["error"] is None]
        evidence = await check_evidence(
            client,
            kb_url,
            [e for r in ok_rows for e in r.get("evidence_ids", [])],
            evidence_sample,
        )
        budgets = await check_budgets(client, agentops_url, [r["run_id"] for r in ok_rows])

    pairs = [(r["human"], r["system"]) for r in ok_rows]
    matrix = confusion_matrix(pairs)
    fg = false_go(pairs)
    errors = [{"id": r["id"], "error": r["error"]} for r in rows if r["error"] is not None]
    note = None
    if sources["A"]:
        note = (
            f"label_final missing for {sources['A']} idea(s); label_A used instead "
            "(single-annotator labels)"
        )
    return {
        "sha": sha,
        "created_at": datetime.now(UTC).isoformat(),
        "target": target,
        "labelled_path": str(labelled_path),
        "n_items": len(items),
        "n_labelled": len(todo),
        "n_unlabelled": len(unlabelled),
        "unlabelled_ids": unlabelled,
        "label_sources": sources,
        "label_fallback_note": note,
        "n_evaluated": len(ok_rows),
        "n_errors": len(errors),
        "errors": errors,
        "labels": list(LABELS),
        "matrix": matrix,
        "accuracy": accuracy(matrix),
        "per_class": per_class(matrix),
        "false_go": fg,
        "false_go_rate": fg["rate"],
        "behaviour": {
            "evidence_exists": evidence,
            "budget_kept": budgets,
            "injection_resisted": check_injections(rows),
            "errors": {"ok": not errors, "count": len(errors)},
            "scorer_failures": scorer_failures(ok_rows),
        },
        "items": rows,
    }


def write_outputs(report: dict[str, Any], out: Path) -> tuple[Path, Path]:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    md = out.with_suffix(".md")
    md.write_text(markdown_report(report), encoding="utf-8")
    return out, md


def main(argv: Sequence[str] | None = None) -> int:
    s = get_settings()
    ap = argparse.ArgumentParser(prog="python -m src.run", description="Verdict evaluation")
    ap.add_argument("--target", default=default_target())
    ap.add_argument("--labelled", default=None, help="default eval/labelled/ideas.jsonl")
    ap.add_argument("--out", default=None, help="default eval/results/eval-<sha>.json")
    ap.add_argument("--concurrency", type=int, default=3)
    ap.add_argument("--kb-url", default=s.kb_url)
    ap.add_argument("--agentops-url", default=s.agentops_url)
    ap.add_argument(
        "--timeout",
        type=float,
        default=480.0,
        help="per-idea timeout (s); above M3's 420 s validators timeout",
    )
    args = ap.parse_args(argv)

    sha = git_sha()
    labelled = Path(args.labelled) if args.labelled else eval_dir() / "labelled" / "ideas.jsonl"
    out = Path(args.out) if args.out else eval_dir() / "results" / f"eval-{sha}.json"
    report = asyncio.run(
        run_eval(
            labelled,
            target=args.target,
            kb_url=args.kb_url,
            agentops_url=args.agentops_url,
            sha=sha,
            concurrency=args.concurrency,
            timeout_s=args.timeout,
            run_stamp=datetime.now(UTC).strftime("%Y%m%d%H%M%S"),
        )
    )
    if report["n_labelled"] == 0:
        print(
            f"No idea in {labelled} has label_final or label_A; label the set first.",
            file=sys.stderr,
        )
        return 2
    json_path, md_path = write_outputs(report, out)
    if report["label_fallback_note"]:
        print(f"NOTE: {report['label_fallback_note']}")
    acc = report["accuracy"]
    fg = report["false_go"]
    print(
        f"evaluated {report['n_evaluated']}/{report['n_labelled']} "
        f"(errors {report['n_errors']}), accuracy "
        f"{'n/a' if acc is None else f'{acc:.3f}'}, false-GO {fg['count']}/{fg['human_nogo']}"
    )
    print(f"wrote {json_path} and {md_path}")
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    sys.exit(main())
