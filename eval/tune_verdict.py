"""Grid-search verdict threshold tuning with 5-fold CV (B-12).

Reads a baseline evaluation JSON (containing ``items`` with ``human``, ``profile``,
``scores``, ``n_sources``, ``n_platforms``), evaluates candidate ``(T_go, T_no, floor)``
triples via M11 ``decide`` using 5-fold CV on objective ``accuracy - 2 * false_go_rate``,
and writes ``eval/results/tuning_summary.json``.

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

    t_go_grid = [64, 68, 70, 72, 75]
    t_no_grid = [40, 45, 50, 55]
    floor_grid = [1.0, 1.5, 2.0]

    candidates: list[dict[str, Any]] = []
    for t_go in t_go_grid:
        for t_no in t_no_grid:
            if t_no >= t_go - 5:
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

    candidates.sort(key=lambda c: (-c["cv_objective"], -c["cv_accuracy"], c["T_go"]))
    best = candidates[0]
    tuned_cfg = copy.deepcopy(base_cfg)
    tuned_cfg["thresholds"] = {"T_go": best["T_go"], "T_no": best["T_no"], "floor": best["floor"]}

    b_acc, b_fg_rate, b_fg_cnt, b_mat = eval_items(usable, base_cfg)
    t_acc, t_fg_rate, t_fg_cnt, t_mat = eval_items(usable, tuned_cfg)

    return {
        "n_usable": len(usable),
        "folds": folds,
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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", default=str(REPO_ROOT / "eval" / "results" / "baseline.json"))
    ap.add_argument("--config", default=str(REPO_ROOT / "config" / "verdict.yaml"))
    ap.add_argument("--out", default=str(REPO_ROOT / "eval" / "results" / "tuning_summary.json"))
    args = ap.parse_args()

    base_data = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
    base_cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    res = grid_search_cv(base_data["items"], base_cfg)
    out_p = Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
    print("Best:", res["best_thresholds"], "CV obj:", res["best_cv"]["cv_objective"])
    print("Before:", {k: res["before"][k] for k in ("accuracy", "false_go_count", "false_go_rate")})
    print("After: ", {k: res["after"][k] for k in ("accuracy", "false_go_count", "false_go_rate")})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
