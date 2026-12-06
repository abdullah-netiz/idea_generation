"""Evaluate base, fine-tuned, and hosted models on the hand-checked test set.

Reports MAE vs human, share within 1.0 point, valid-JSON rate, share of real evidence ids,
latency p50/p95 (ms), cost per score (USD), and finds one example where fine-tuning did not help.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import time
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TEST = Path(__file__).resolve().parent / "data" / "test_meta.jsonl"
DEFAULT_OUT = Path(__file__).resolve().parent / "results" / "comparison.json"


def extract_json(text: str) -> dict[str, Any]:
    t = text.strip()
    if t.startswith("```"):
        t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.IGNORECASE | re.DOTALL).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        s, e = t.find("{"), t.rfind("}")
        if s != -1 and e > s:
            return json.loads(t[s : e + 1])
        raise


def percentile(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, round((p / 100.0) * (len(s) - 1))))
    return round(s[idx], 1)


def compute_metrics(records: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(records)
    if n == 0:
        return {}
    valid_json = sum(1 for r in records if r["valid_json"])
    real_ev = sum(1 for r in records if r["real_evidence"])
    abs_errs = [r["abs_error"] for r in records if r["abs_error"] is not None]
    within_1 = sum(1 for e in abs_errs if e <= 1.0)
    latencies = [r["latency_ms"] for r in records]
    costs = [r["cost_usd"] for r in records]
    return {
        "n_examples": n,
        "mae": round(statistics.mean(abs_errs), 3) if abs_errs else None,
        "within_1_pt_rate": round(within_1 / len(abs_errs), 3) if abs_errs else 0.0,
        "valid_json_rate": round(valid_json / n, 3),
        "real_evidence_rate": round(real_ev / n, 3),
        "latency_p50_ms": percentile(latencies, 50),
        "latency_p95_ms": percentile(latencies, 95),
        "cost_per_score_usd": round(statistics.mean(costs), 6),
    }


def score_record(
    row: dict[str, Any],
    raw_text: str | None,
    latency_ms: float,
    cost_usd: float,
    strict: bool = True,
) -> dict[str, Any]:
    human_lbl = row["label"]
    valid_ids = set(row["valid_evidence_ids"])
    parsed: dict[str, Any] | None = None
    valid_json = False
    real_evidence = False
    abs_error: float | None = None
    pred_score: float | None = None

    if raw_text is not None:
        try:
            parsed = extract_json(raw_text)
            has_contract = (
                isinstance(parsed, dict) and "abstained" in parsed and "evidence_ids" in parsed
            )
            if isinstance(parsed, dict) and (has_contract or (not strict and "score" in parsed)):
                valid_json = True
                ev_ids = parsed.get("evidence_ids") or []
                if parsed.get("abstained"):
                    real_evidence = not valid_ids or len(ev_ids) == 0
                else:
                    real_evidence = bool(ev_ids) and all(e in valid_ids for e in ev_ids)
                if parsed.get("score") is not None:
                    pred_score = float(parsed["score"])
        except Exception:
            valid_json = False

    if human_lbl.get("score") is not None and pred_score is not None:
        abs_error = round(abs(pred_score - float(human_lbl["score"])), 3)
    elif human_lbl.get("abstained") and parsed and parsed.get("abstained"):
        abs_error = 0.0
    elif human_lbl.get("score") is not None and valid_json:
        # Abstained when human scored -> penalty of human score distance
        abs_error = round(float(human_lbl["score"]), 3)

    return {
        "example_id": row["example_id"],
        "dimension": row["dimension"],
        "human_score": human_lbl.get("score"),
        "pred_score": pred_score,
        "valid_json": valid_json,
        "real_evidence": real_evidence,
        "abs_error": abs_error,
        "latency_ms": round(latency_ms, 1),
        "cost_usd": cost_usd,
        "raw_text": (raw_text or "")[:300],
    }


SCHEMA_SUFFIX = (
    ' Return JSON only matching: {"score": 0..5 step 0.5 or null, '
    '"confidence": 0..1, "evidence_ids": [<cited ids>], '
    '"reason": "<short>", "abstained": true|false}.'
)


def run_openai_endpoint(
    rows: list[dict[str, Any]],
    *,
    base_url: str,
    model: str,
    api_key: str | None,
    in_price_per_m: float,
    out_price_per_m: float,
    delay: float = 0.0,
    max_tokens: int = 256,
    include_schema: bool = False,
    json_mode: bool = False,
) -> list[dict[str, Any]]:
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    url = f"{base_url.rstrip('/')}/chat/completions"
    results: list[dict[str, Any]] = []
    with httpx.Client() as client:
        for idx, row in enumerate(rows, 1):
            msgs = [dict(m) for m in row["messages"][:2]]
            if include_schema and msgs:
                msgs[0] = {**msgs[0], "content": msgs[0]["content"] + SCHEMA_SUFFIX}
            payload: dict[str, Any] = {
                "model": model,
                "messages": msgs,
                "temperature": 0.0,
                "max_tokens": max_tokens,
            }
            if json_mode:
                payload["response_format"] = {"type": "json_object"}
            t0 = time.perf_counter()
            raw_text: str | None = None
            cost = 0.0
            try:
                for attempt in range(5):
                    resp = client.post(url, headers=headers, json=payload, timeout=60.0)
                    if resp.status_code == 429:
                        time.sleep(float(resp.headers.get("Retry-After", 4 + attempt * 2)))
                        continue
                    resp.raise_for_status()
                    body = resp.json()
                    raw_text = body["choices"][0]["message"]["content"]
                    usage = body.get("usage") or {}
                    cost = (
                        usage.get("prompt_tokens", 0) * in_price_per_m
                        + usage.get("completion_tokens", 0) * out_price_per_m
                    ) / 1_000_000
                    break
            except Exception as exc:
                raw_text = json.dumps({"error": str(exc)})
            lat = (time.perf_counter() - t0) * 1000.0
            results.append(score_record(row, raw_text, lat, cost))
            if delay > 0:
                time.sleep(delay)
            if idx % 10 == 0 or idx == len(rows):
                print(f"  [{model}] {idx}/{len(rows)}", flush=True)
    return results


def load_preds_file(rows: list[dict[str, Any]], preds_path: Path) -> list[dict[str, Any]]:
    preds = json.loads(preds_path.read_text(encoding="utf-8"))
    return [
        score_record(
            row,
            item.get("raw_text"),
            float(item.get("latency_ms", 0.0)),
            0.0,
        )
        for row, item in zip(rows, preds, strict=True)
    ]


def find_failure_example(
    ft_records: list[dict[str, Any]],
    hosted_records: list[dict[str, Any]],
    base_records: list[dict[str, Any]],
) -> dict[str, Any] | None:
    by_host = {r["example_id"]: r for r in hosted_records}
    by_base = {r["example_id"]: r for r in base_records}
    worst: tuple[float, dict[str, Any]] | None = None
    for r in ft_records:
        ft_err = float(r["abs_error"]) if r.get("abs_error") is not None else 5.0
        h = by_host.get(r["example_id"], {})
        b = by_base.get(r["example_id"], {})
        h_err = float(h["abs_error"]) if h.get("abs_error") is not None else 5.0
        b_err = float(b["abs_error"]) if b.get("abs_error") is not None else 5.0
        gap = ft_err - min(h_err, b_err)
        if not r["valid_json"] or not r["real_evidence"] or gap > 0:
            candidate = {
                "example_id": r["example_id"],
                "dimension": r["dimension"],
                "human_score": r["human_score"],
                "finetuned": {
                    "score": r["pred_score"],
                    "valid_json": r["valid_json"],
                    "real_evidence": r["real_evidence"],
                    "abs_error": r["abs_error"],
                },
                "hosted": {"score": h.get("pred_score"), "abs_error": h.get("abs_error")},
                "base": {"score": b.get("pred_score"), "abs_error": b.get("abs_error")},
            }
            if worst is None or gap > worst[0]:
                worst = (gap, candidate)
    return worst[1] if worst else None


def main() -> None:
    load_dotenv(REPO_ROOT / ".env")
    parser = argparse.ArgumentParser(description="Compare base, fine-tuned, and hosted models.")
    parser.add_argument("--test", default=str(DEFAULT_TEST))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument(
        "--base-url", default=os.environ.get("BASE_LLAMA_URL", "http://localhost:8081/v1")
    )
    parser.add_argument("--base-model", default="qwen2.5-1.5b-base")
    parser.add_argument(
        "--ft-url", default=os.environ.get("FT_LLAMA_URL", "http://localhost:8082/v1")
    )
    parser.add_argument("--ft-model", default="scorer-lora-v1")
    parser.add_argument("--base-preds", default=None, help="Precomputed Colab base_preds.json")
    parser.add_argument("--ft-preds", default=None, help="Precomputed Colab ft_preds.json")
    parser.add_argument("--skip-base", action="store_true")
    parser.add_argument("--skip-ft", action="store_true")
    parser.add_argument("--skip-hosted", action="store_true")
    parser.add_argument("--hosted-delay", type=float, default=10.5)
    parser.add_argument("--hosted-model", default=None)
    parser.add_argument("--hosted-max-tokens", type=int, default=256)
    args = parser.parse_args()

    rows = [json.loads(line) for line in Path(args.test).open(encoding="utf-8") if line.strip()]
    summary: dict[str, Any] = {"n_test": len(rows), "models": {}, "per_model_records": {}}

    if args.base_preds:
        base_rec = load_preds_file(rows, Path(args.base_preds))
        summary["models"]["base"] = compute_metrics(base_rec)
        summary["per_model_records"]["base"] = base_rec
    elif not args.skip_base:
        base_rec = run_openai_endpoint(
            rows,
            base_url=args.base_url,
            model=args.base_model,
            api_key=None,
            in_price_per_m=0.0,
            out_price_per_m=0.0,
        )
        summary["models"]["base"] = compute_metrics(base_rec)
        summary["per_model_records"]["base"] = base_rec
    else:
        base_rec = []

    if args.ft_preds:
        ft_rec = load_preds_file(rows, Path(args.ft_preds))
        summary["models"]["fine_tuned"] = compute_metrics(ft_rec)
        summary["per_model_records"]["fine_tuned"] = ft_rec
    elif not args.skip_ft:
        ft_rec = run_openai_endpoint(
            rows,
            base_url=args.ft_url,
            model=args.ft_model,
            api_key=None,
            in_price_per_m=0.0,
            out_price_per_m=0.0,
        )
        summary["models"]["fine_tuned"] = compute_metrics(ft_rec)
        summary["per_model_records"]["fine_tuned"] = ft_rec
    else:
        ft_rec = []

    if not args.skip_hosted:
        hosted_rec = run_openai_endpoint(
            rows,
            base_url=os.environ.get("HOSTED_LLM_BASE_URL", "https://api.groq.com/openai/v1"),
            model=args.hosted_model or os.environ.get("HOSTED_LLM_MODEL", "qwen/qwen3.8-27b"),
            api_key=os.environ.get("HOSTED_LLM_API_KEY"),
            in_price_per_m=0.15,
            out_price_per_m=0.45,
            delay=args.hosted_delay,
            max_tokens=max(args.hosted_max_tokens, 400),
            include_schema=True,
            json_mode=True,
        )
        summary["models"]["hosted"] = compute_metrics(hosted_rec)
        summary["per_model_records"]["hosted"] = hosted_rec
    else:
        hosted_rec = []

    if ft_rec:
        summary["failure_case"] = find_failure_example(ft_rec, hosted_rec, base_rec)

    out_p = Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary["models"], indent=2))
    if summary.get("failure_case"):
        print("Failure case:", json.dumps(summary["failure_case"], indent=2))


if __name__ == "__main__":
    main()
