"""Grid-search verdict threshold tuning with 5-fold CV (B-12).

Reads a baseline evaluation JSON (containing ``items`` with ``human``, ``profile``,
``scores``, ``n_sources``, ``n_platforms``), evaluates candidate ``(T_go, T_no, floor)``
triples via M11 ``decide`` using 5-fold CV on objective ``accuracy - 2 * false_go_rate``,
and writes ``eval/results/tuning_summary.json``.

The fold "CV" numbers are in-sample (the thresholds are chosen on the same ideas), so the
output also has ``nested_cv``: thresholds chosen without the held-out fold, scored on it.

Usage:
    python eval/tune_verdict.py --baseline eval/results/baseline.json
"""

from __future__ import annotations

import argparse
import copy
import importlib.util
import json
import random
import sys
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
VERDICT_SRC = REPO_ROOT / "services" / "verdict"
for p in (
    str(REPO_ROOT / "libs" / "contracts"),
    str(REPO_ROOT / "libs" / "common"),
    str(VERDICT_SRC),
):
    if p not in sys.path:
        sys.path.insert(0, p)

from contracts import VerdictRequest  # noqa: E402
from src.engine import EngineConfig, decide  # type: ignore[import-not-found]  # noqa: E402

_mspec = importlib.util.spec_from_file_location(
    "eval_metrics", REPO_ROOT / "jobs" / "evaluation" / "src" / "metrics.py"
)
assert _mspec and _mspec.loader
_metrics = importlib.util.module_from_spec(_mspec)
_mspec.loader.exec_module(_metrics)
accuracy = _metrics.accuracy
confusion_matrix = _metrics.confusion_matrix
false_go = _metrics.false_go
markdown_matrix = _metrics.markdown_matrix
scorer_failures = _metrics.scorer_failures


def eval_items(
    items: list[dict[str, Any]],
    cfg_dict: dict[str, Any],
) -> tuple[float, float, int, dict[str, dict[str, int]]]:
    cfg = EngineConfig.from_dict(cfg_dict)
    pairs: list[tuple[str, str]] = []
    for it in items:
        if not it.get("scores") or not it.get("profile"):
            continue
        req = VerdictRequest(
            idea_id=it["id"],
            version=1,
            run_id=it["run_id"],
            profile=it["profile"],
            scores=it["scores"],
            n_sources=int(it.get("n_sources", 0)),
            n_platforms=int(it.get("n_platforms", 0)),
        )
        verdict = decide(req, cfg)
        pairs.append((it["human"], verdict.verdict))
    mat = confusion_matrix(pairs)
    acc = accuracy(mat) or 0.0
    fg = false_go(pairs)
    fg_rate = float(fg["rate"] or 0.0)
    return acc, fg_rate, int(fg["count"]), mat


def objective(acc: float, fg_rate: float) -> float:
    return round(acc - 2.0 * fg_rate, 4)


def grid_search_cv(
    items: list[dict[str, Any]],
    base_cfg: dict[str, Any],
    *,
    folds: int = 5,
    seed: int = 42,
) -> dict[str, Any]:
    usable = [
        it for it in items if it.get("scores") and it.get("profile") and it.get("error") is None
    ]
    rng = random.Random(seed)
    shuffled = list(usable)
    rng.shuffle(shuffled)
    fold_buckets = [shuffled[i::folds] for i in range(folds)]

    cur = base_cfg["thresholds"]
    cur_t = (float(cur["T_go"]), float(cur["T_no"]), float(cur["floor"]))
    # the current values are always a candidate, so "no change" can win
    t_go_grid = sorted({64.0, 68.0, 70.0, 72.0, 75.0, cur_t[0]})
    t_no_grid = sorted({40.0, 45.0, 50.0, 55.0, cur_t[1]})
    floor_grid = sorted({1.0, 1.5, 2.0, cur_t[2]})

    candidates: list[dict[str, Any]] = []
    for t_go in t_go_grid:
        for t_no in t_no_grid:
            if t_no >= t_go - 5 and (t_go, t_no) != cur_t[:2]:
                continue
            for fl in floor_grid:
                fold_objs: list[float] = []
                fold_accs: list[float] = []
                fold_fgs: list[float] = []
                for val_bucket in fold_buckets:
                    if not val_bucket:
                        continue
                    cfg = copy.deepcopy(base_cfg)
                    cfg["thresholds"] = {"T_go": t_go, "T_no": t_no, "floor": fl}
                    acc, fg_rate, _, _ = eval_items(val_bucket, cfg)
                    fold_accs.append(acc)
                    fold_fgs.append(fg_rate)
                    fold_objs.append(objective(acc, fg_rate))
                mean_obj = sum(fold_objs) / len(fold_objs) if fold_objs else -999.0
                cv_acc = round(sum(fold_accs) / len(fold_accs), 4) if fold_accs else 0.0
                cv_fg = round(sum(fold_fgs) / len(fold_fgs), 4) if fold_fgs else 0.0
                candidates.append(
                    {
                        "T_go": t_go,
                        "T_no": t_no,
                        "floor": fl,
                        "cv_objective": round(mean_obj, 4),
                        "cv_accuracy": cv_acc,
                        "cv_false_go_rate": cv_fg,
                    }
                )

    def _distance(c: dict[str, Any]) -> float:
        return (
            abs(c["T_go"] - cur_t[0]) / 10
            + abs(c["T_no"] - cur_t[1]) / 10
            + abs(c["floor"] - cur_t[2])
        )

    # Ties are broken towards the current thresholds, never towards an arbitrary grid corner:
    # if the labelled set cannot tell candidates apart, there is no evidence to change anything.
    candidates.sort(key=lambda c: (-c["cv_objective"], -c["cv_accuracy"], _distance(c)))
    current = next(c for c in candidates if (c["T_go"], c["T_no"], c["floor"]) == cur_t)
    best = candidates[0]
    if best["cv_objective"] <= current["cv_objective"] + 1e-9:
        best = current
    n_tied = sum(1 for c in candidates if abs(c["cv_objective"] - best["cv_objective"]) < 1e-9)
    tuned_cfg = copy.deepcopy(base_cfg)
    tuned_cfg["thresholds"] = {"T_go": best["T_go"], "T_no": best["T_no"], "floor": best["floor"]}

    b_acc, b_fg_rate, b_fg_cnt, b_mat = eval_items(usable, base_cfg)
    t_acc, t_fg_rate, t_fg_cnt, t_mat = eval_items(usable, tuned_cfg)

    sf = scorer_failures(usable)
    warnings: list[str] = []
    if not sf["ok"]:
        warnings.append(
            f"{sf['failed']}/{sf['total']} dimension scores are scorer failures "
            f"({sf['share']:.1%}); the baseline measures timeouts, not verdict quality"
        )
    if n_tied == len(candidates):
        warnings.append(f"all {n_tied} candidates tie; thresholds left unchanged")

    return {
        "n_usable": len(usable),
        "folds": folds,
        "changed": best is not current,
        "n_candidates": len(candidates),
        "n_tied_with_best": n_tied,
        "scorer_failures": sf,
        "warnings": warnings,
        "best_thresholds": {"T_go": best["T_go"], "T_no": best["T_no"], "floor": best["floor"]},
        "best_cv": best,
        "before": {
            "thresholds": base_cfg["thresholds"],
            "accuracy": round(b_acc, 4),
            "false_go_count": b_fg_cnt,
            "false_go_rate": round(b_fg_rate, 4),
            "objective": objective(b_acc, b_fg_rate),
            "matrix": b_mat,
            "matrix_md": markdown_matrix(b_mat),
        },
        "after": {
            "thresholds": tuned_cfg["thresholds"],
            "accuracy": round(t_acc, 4),
            "false_go_count": t_fg_cnt,
            "false_go_rate": round(t_fg_rate, 4),
            "objective": objective(t_acc, t_fg_rate),
            "matrix": t_mat,
            "matrix_md": markdown_matrix(t_mat),
        },
        "top_5": candidates[:5],
    }


def nested_cv(
    items: list[dict[str, Any]],
    base_cfg: dict[str, Any],
    *,
    folds: int = 5,
    seed: int = 7,
) -> dict[str, Any]:
    """Held-out estimate of the whole tuning procedure.

    ``grid_search_cv`` picks thresholds on the same ideas it reports on, so its numbers are
    in-sample. Here, for each outer fold, the thresholds are chosen by ``grid_search_cv`` on the
    other folds only and the held-out fold is scored with them; the held-out predictions of all
    folds are pooled. This is what the tuned thresholds can be expected to do on new ideas
    (with the caveat that 40 ideas give a wide spread).
    """
    usable = [
        it for it in items if it.get("scores") and it.get("profile") and it.get("error") is None
    ]
    rng = random.Random(seed)
    shuffled = list(usable)
    rng.shuffle(shuffled)
    outer = [shuffled[i::folds] for i in range(folds)]
    pairs: list[tuple[str, str]] = []
    chosen: list[dict[str, float]] = []
    for k, test in enumerate(outer):
        if not test:
            continue
        train = [it for j, b in enumerate(outer) if j != k for it in b]
        inner = grid_search_cv(train, base_cfg, folds=max(2, folds - 1))
        th = inner["best_thresholds"]
        chosen.append(th)
        cfg = EngineConfig.from_dict({**copy.deepcopy(base_cfg), "thresholds": th})
        for it in test:
            req = VerdictRequest(
                idea_id=it["id"],
                version=1,
                run_id=it["run_id"],
                profile=it["profile"],
                scores=it["scores"],
                n_sources=int(it.get("n_sources", 0)),
                n_platforms=int(it.get("n_platforms", 0)),
            )
            pairs.append((it["human"], decide(req, cfg).verdict))
    mat = confusion_matrix(pairs)
    acc = accuracy(mat) or 0.0
    fg = false_go(pairs)
    return {
        "outer_folds": folds,
        "n_held_out": len(pairs),
        "held_out_accuracy": round(acc, 4),
        "held_out_false_go_count": int(fg["count"]),
        "held_out_false_go_rate": round(float(fg["rate"] or 0.0), 4),
        "thresholds_per_fold": chosen,
        "matrix_md": markdown_matrix(mat),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", default=str(REPO_ROOT / "eval" / "results" / "baseline.json"))
    ap.add_argument("--config", default=str(REPO_ROOT / "config" / "verdict.yaml"))
    ap.add_argument("--out", default=str(REPO_ROOT / "eval" / "results" / "tuning_summary.json"))
    args = ap.parse_args()

    base_data = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
    base_cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    res = grid_search_cv(base_data["items"], base_cfg)
    res["nested_cv"] = nested_cv(base_data["items"], base_cfg)
    out_p = Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
    for w in res["warnings"]:
        print("WARNING:", w)
    print("Changed:", res["changed"], f"({res['n_tied_with_best']}/{res['n_candidates']} tied)")
    print("Best:", res["best_thresholds"], "CV obj:", res["best_cv"]["cv_objective"])
    print("Before:", {k: res["before"][k] for k in ("accuracy", "false_go_count", "false_go_rate")})
    print("After: ", {k: res["after"][k] for k in ("accuracy", "false_go_count", "false_go_rate")})
    nc = res["nested_cv"]
    print(
        "Held-out (nested CV):",
        {k: nc[k] for k in ("held_out_accuracy", "held_out_false_go_count", "n_held_out")},
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
