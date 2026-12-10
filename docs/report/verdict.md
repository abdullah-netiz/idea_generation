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

- **Weights** (sum to `100`, `config/verdict.yaml`, unchanged since `w1`; current label `weights_version: w4`, see §6):
  - `startup`: Demand 25, Competition 20, Differentiation 20, Feasibility 15, Risk 15, Learning 5
  - `portfolio`: Demand 15, Competition 15, Differentiation 15, Feasibility 25, Risk 10, Learning 20
  - `course_project`: Demand 10, Competition 10, Differentiation 15, Feasibility 35, Risk 10, Learning 20
- **Weighted score (`0..100`):** `sum(w_i * s_i) / 5.0`
- **Confidence (`0..1`):** `0.7 * mean(conf_i) + 0.3 * min(1.0, n_sources / 5)`. If `< 0.5`, returns `INSUFFICIENT_EVIDENCE`.
- **Thresholds (current `w4`: `T_go=75`, `T_no=55`, `floor=1.5`, tuned on the first evaluation run with real scores; see §6. The earlier `64/40/1.0` was withdrawn):**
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

## 6. Labels, Tuning and Results

**Labels.** Both members labelled all 40 ideas (`eval/labelled/ideas.jsonl`) blind to each other: `37/40` raw agreement, Cohen's κ `0.899`; the three disagreements were resolved into `label_final` (`GO 11`, `PIVOT 7`, `NO-GO 12`, `INSUFFICIENT_EVIDENCE 10`).

**Tuning** (`eval/tune_verdict.py`): grid `T_go ∈ {64..75}`, `T_no ∈ {40..55}`, `floor ∈ {1.0, 1.5, 2.0}` (60 candidates), objective `accuracy − 2 × false-GO rate` because a false GO is the worst error (Guide §10). Current thresholds are kept unless a candidate is strictly better. Since 2026-12-10 the tuner also reports **nested CV**: each outer fold picks thresholds on the other folds and is scored once, which gives an honest held-out number (the plain CV score of the winner was in-sample).

| Run | Date | Scorer / thresholds | Errors | Scorer failures | Accuracy | False GO |
|---|---|---|---:|---:|---:|---:|
| baseline (old) | 12-06 | v1 CPU, `w2` | 0 | **222/240** | 0.275 | 0/12 |
| 2 | 12-07 | v2b GPU, `70/50/1.5` (`w3`) | 0 | 0/240 | 0.175 | 2/12 |
| 4 | 12-07 | v2b GPU, `75/55/1.5` (`w4`) | 0 | 0/240 | 0.250 | 0/12 |
| **5 (baseline)** | **12-10** | **v2b GPU, `w4`, KB `13,661` cards, fixed cache** | **0** | **0/240** | **0.275** | **0/12** |

- The first tuning (`w2`) was withdrawn: `222/240` scores of that baseline were scorer timeouts, so every candidate tied and the "best" was a tie-break (ADR-005). The evaluation gate now fails runs with more than 10% scorer failures.
- On run 2 (the first run with real scores) the best candidate was `75/55/1.5` (`w4`): accuracy `0.175 → 0.325`, false GO `2 → 0`. Nested CV on run 2 gives held-out `0.325` (every fold picked `75/55/1.5`); on run 4 `0.275`; on run 5 `0.275` with `0` false GO and no change of thresholds. So the expected accuracy of `w4` on ideas like these is about `0.28–0.33`.
- **A cache bug affected run 4:** `L21` (20 h, label NO-GO) and `L22` (same idea, 200 h, label PIVOT) share an evaluation profile id, and the verdict and scorer cache keys did not include the profile's contents, so `L21` received `L22`'s cached PIVOT. Keys now carry a profile fingerprint; in run 5 `L21` is `NO-GO` ("needs 46 h, has 20 h") and `L22` `PIVOT`.
- **What is still wrong (run 5):** GO recall `0/11` (10 GOs become PIVOT), INSUFFICIENT_EVIDENCE recall `1/10`, and 33 of 40 verdicts are PIVOT. The scorer is cautious and the evidence gate almost always passes; a four-times larger KB did not change this. Behaviour checks all pass (`evidence_exists 50/50`, `budget_kept 40/40`, `injection_resisted 2/2`, `0` errors).

**Before tuning** (run 2, `70/50/1.5`) and **after** (run 5, `75/55/1.5`), rows = human label:

| human \ system | GO | PIVOT | NO-GO | IE | | GO | PIVOT | NO-GO | IE |
|---|---:|---:|---:|---:|---|---:|---:|---:|---:|
| **GO** (11) | 0 | 10 | 1 | 0 | | 0 | 10 | 1 | 0 |
| **PIVOT** (7) | 2 | 4 | 1 | 0 | | 0 | 6 | 1 | 0 |
| **NO-GO** (12) | 2 | 7 | 3 | 0 | | 0 | 8 | 4 | 0 |
| **IE** (10) | 1 | 8 | 1 | 0 | | 0 | 9 | 0 | 1 |

Files: `eval/results/runs/2026-12-07/`, `eval/results/runs/2026-12-10/` (run 5, `tune-run5.json`), `eval/results/baseline.json` (= run 5). All runs and the withdrawn `w2` matrices: `docs/report/details/verdict.md`.
