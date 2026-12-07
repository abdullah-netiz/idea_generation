# Verdict Engine Design (M11)

Where the description's prose and its figures disagree (floor rule, which score the sensitivity check moves, four vs six scorers, challenge order), the choices are recorded in `docs/decisions/ADR-005`.

## 1. Decision Flow & Hard Gates

Models never output the final verdict. They produce evidence-backed `DimensionScore` objects (`0..5`, `confidence` in `0..1`, non-empty `evidence_ids` unless `abstained=True`). M11 evaluates in strict order (`services/verdict/src/engine/`):

1. **Evidence gate** (`gates.py`): requires `n_sources >= 3` and `n_platforms >= 2` (`config/verdict.yaml`). Failure returns `INSUFFICIENT_EVIDENCE` listing exactly what is missing.
2. **Feasibility gate**: requires `estimated_hours <= profile.available_hours` (`hours_per_week * weeks_available * team_size`). Failure returns `NO-GO` stating `"needs Xh, has Yh"`.
3. **Risk gate**: requires `risk_blocker is None`. Failure returns `NO-GO` naming the blocker.
4. **Duplicate gate**: if `duplicate_of` is set, requires `differentiation >= 3.0`. Failure returns `NO-GO` naming the existing product.
5. **Abstention check**: if any of the first five dimensions (`demand_pain`, `competition`, `differentiation`, `feasibility`, `risk`) is abstained, returns `INSUFFICIENT_EVIDENCE` naming it.

## 2. Weighted Scoring, Confidence & Thresholds

- **Weights** (sum to `100`, `config/verdict.yaml`, unchanged since `w1`; current label `weights_version: w3`, see §6):
  - `startup`: Demand 25, Competition 20, Differentiation 20, Feasibility 15, Risk 15, Learning 5
  - `portfolio`: Demand 15, Competition 15, Differentiation 15, Feasibility 25, Risk 10, Learning 20
  - `course_project`: Demand 10, Competition 10, Differentiation 15, Feasibility 35, Risk 10, Learning 20
- **Weighted score (`0..100`):** `sum(w_i * s_i) / 5.0`
- **Confidence (`0..1`):** `0.7 * mean(conf_i) + 0.3 * min(1.0, n_sources / 5)`. If `< 0.5`, returns `INSUFFICIENT_EVIDENCE`.
- **Thresholds (current: `T_go=70`, `T_no=50`, `floor=1.5`, the starting values; see §6 for why the tuned `64/40/1.0` was withdrawn):**
  - `score >= T_go` and no first-five dimension `< floor` → `GO`
  - `score >= T_no` (or a floor breach with `score >= T_no`) → `PIVOT` (weakest dimension named)
  - `score < T_no` (with or without a floor breach, as in Figure 4 of the description) → `NO-GO`

## 3. Challenge, Sensitivity & What-If

- **Challenge (`challenge.py`):** each accepted evidence-backed objection subtracts `0.5` from that dimension's score (capped at `-1.0` total per dimension) and `0.1` from its confidence.
- **Sensitivity (`sensitivity.py`):** 14 perturbed runs — each of the 6 weights shifted `±20%` (difference redistributed proportionally across the remaining weights so weights always sum to 100) plus the least-confident dimension shifted `±1.0`. If any run changes the verdict, `stability = "BORDERLINE"` and `flips` lists every flip; otherwise `"STABLE"`.
- **What-If (`whatif.py`):** searches for the smallest single change (dimension score steps of `0.5`, scope reductions `[0.9, 0.8, 0.7, 0.6, 0.5]`, hours/week increases, or clearing gates) that achieves `GO`, preferring `STABLE GO`.

## 4. Worked Example (Verified in `tests/test_worked_example.py`)

For goal `portfolio` (`15/15/15/25/10/20`) and scores Demand `3.5`, Competition `2.0`, Differentiation `3.0`, Feasibility `4.0`, Risk `3.5`, Learning `4.5` (all gates pass):
- Weighted score = `(15*3.5 + 15*2.0 + 15*3.0 + 25*4.0 + 10*3.5 + 20*4.5) / 5 = 352.5 / 5 = 70.5` → **`GO`**.
- Sensitivity run lowering Feasibility weight by `20%` (`25 → 20`, redistributing `5` points proportionally) yields weighted score `≈ 69.87` → flips to `PIVOT`, so the verdict card reports **`GO, BORDERLINE`** (`"feasibility weight −20% → PIVOT (69.9)"`).
- What-if search recommends raising Competition `2.0 → 3.0`: new weighted score becomes **`73.5`**, and under the same `-20%` Feasibility shift becomes `≈ 73.07 >= 70.0` → **`STABLE GO`**.

## 5. Rubrics (6 of 6)

`rubrics/{demand_pain,competition,differentiation,feasibility,risk,learning}.yaml` (`rubrics/VERSION: r2`; each file is `version: 1`) have `0..5` anchors, a worked example at every level, `alpha: 0.6` blending (`alpha * model_score + (1 - alpha) * feature_score`), and deterministic `feature_mapping` rules matching `services/analyst` `POST /features` outputs (`test_rubrics.py` verifies exact feature-name alignment).

## 6. Tuning Results & Confusion Matrices

- **Inter-Annotator Agreement (`eval/labelled/ideas.jsonl`):**
  - Member B blindly labelled all `40` ideas (`L01`–`L40`) without seeing `label_A` or `notes_A`.
  - `python eval/labelled/kappa.py`: **`40/40`** labelled by both, **`37/40`** raw agreement, **Cohen's $\kappa = 0.899$ (`almost perfect`)**.
  - Disagreements (`L27`, `L28`, `L38`) were resolved into `label_final` (`GO=11`, `PIVOT=7`, `NO-GO=12`, `INSUFFICIENT_EVIDENCE=10`).
- **Live Cluster Baseline (`eval/results/baseline.json` @ `24136e0`):**
  - `40/40` evaluated (`0` request errors), **Accuracy `0.275` (`11/40`)**, **False-GO `0/12`**.
  - Behaviour checks: `evidence_exists: PASS (3/3)`, `budget_kept: PASS (40/40)`, `injection_resisted: PASS (2/2)`, `errors: PASS (0)`.
  - **This run does not measure verdict quality.** `222` of its `240` dimension scores are scorer failures (M9 turned a scorer timeout or error into an abstention with `model: "abstained"` and reason *"Scorer unavailable or timed out"*); `15` are real model abstentions and only `3` are scores. `39/40` ideas pass the evidence gate (`≥3` sources, `≥2` platforms). Re-running M11 on the stored scores reproduces all 40 verdicts: the `37` `INSUFFICIENT_EVIDENCE` come from the abstention check (no evidence-backed score for the first five dimensions), not from the evidence gate, and the `3` `NO-GO` from the feasibility gate (e.g. `L21`: needs 46 h, has 20 h). The `errors` check passed because it only counts failed HTTP calls; the evaluation job now also reports `scorer_failures` and `scripts/check_eval.sh` fails a run where more than 10% of scores are scorer failures.
- **5-Fold CV Threshold Tuning (`eval/tune_verdict.py`, objective `accuracy - 2 * false_go_rate`):**
  - Grid: `T_go ∈ {64, 68, 70, 72, 75}`, `T_no ∈ {40, 45, 50, 55}`, `floor ∈ {1.0, 1.5, 2.0}` (60 candidates).
  - **All 60 candidates have the same CV objective (`0.275`).** The `w2` values (`T_go = 64`, `T_no = 40`, `floor = 1.0`) were picked only by the tie-break (lowest `T_go`, then grid order), not by the data. Lowering `T_go` without evidence makes GO easier, the error Guide §10 calls worse, so the thresholds are back at the starting values `70 / 50 / 1.5`, labelled `weights_version: w3` so verdicts cached under `w2` are not reused (ADR-005).
  - `tune_verdict.py` now keeps the current thresholds unless a candidate is strictly better, and warns when the baseline is mostly scorer failures (both warnings fire on `baseline.json`).
  - Real tuning needs an evaluation run with scores (remaining work: deploy the scorer with a timeout it can meet, re-run the 40 ideas, then tune).

### `w2` (`T_go=64, T_no=40, floor=1.0`), on `baseline.json`

| human \ system | GO | PIVOT | NO-GO | INSUFFICIENT_EVIDENCE | total |
|---|---:|---:|---:|---:|---:|
| **GO** | 0 | 0 | 1 | 10 | 11 |
| **PIVOT** | 0 | 0 | 1 | 6 | 7 |
| **NO-GO** | 0 | 0 | 1 | 11 | 12 |
| **INSUFFICIENT_EVIDENCE** | 0 | 0 | 0 | 10 | 10 |

### `w3` = starting values (`T_go=70, T_no=50, floor=1.5`), on the same run: identical, because no threshold can move an abstained idea

| human \ system | GO | PIVOT | NO-GO | INSUFFICIENT_EVIDENCE | total |
|---|---:|---:|---:|---:|---:|
| **GO** | 0 | 0 | 1 | 10 | 11 |
| **PIVOT** | 0 | 0 | 1 | 6 | 7 |
| **NO-GO** | 0 | 0 | 1 | 11 | 12 |
| **INSUFFICIENT_EVIDENCE** | 0 | 0 | 0 | 10 | 10 |

**Repeated run (2026-12-06, `eval-a9eb39b`, 40/40 stored):** using hosted scoring (`SCORER_MODE=hosted`), accuracy was again `27.5%` (`11/40`) with `0/12` false-GO: `36` `INSUFFICIENT_EVIDENCE`, `3` `NO-GO`, `1` `PIVOT`. `171` of `240` dimension scores failed with a scorer service error (the hosted provider was rate-limiting), so this run does not measure the hosted scorer fairly. `baseline.json` is unchanged.
