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

## 6. Tuning Results & Confusion Matrices

### 6.0 Current result (2026-12-07, re-run 2026-12-10): `w4` = `T_go 75 / T_no 55 / floor 1.5`

The earlier baselines below (6.1) were measured while almost every scorer call failed, so they could not tune anything. On 2026-12-07 the scorer was moved to the GPU (Ollama on the host serving the same Q4_K_M GGUF, see Platform §5), with `SCORER_MAX_INFLIGHT=3` / `LLAMA_MAX_INFLIGHT=3`, and the 40 labelled ideas were run again on the same KB. All result files are in `eval/results/runs/2026-12-07/`.

| Run | Scorer | Thresholds | Evaluated (errors) | Scorer failures | Accuracy | False GO (of 12 human NO-GO) |
|---|---|---|---|---|---:|---:|
| 1 | v1 GGUF, llama.cpp CPU (hosted fallback `qwen2.5:7b-instruct`) | 70/50/1.5 (`w3`) | 37/40 (3) | 3/222 (1.4%) | 0.297 | 0/10 |
| 2 | v2b GGUF, Ollama GPU | 70/50/1.5 (`w3`) | 40/40 (0) | 0/240 | 0.175 | 2/12 |
| 3 | v1 GGUF, Ollama GPU | 70/50/1.5 (`w3`) | 40/40 (0) | 0/240 | 0.375 | 4/12 |
| 4 | v2b GGUF, Ollama GPU | 75/55/1.5 (`w4`) | 40/40 (0) | 0/240 | 0.250 | 0/12 |
| **5 (baseline, 2026-12-10)** | **v2b GGUF, Ollama GPU; KB `13,661` cards; profile-aware cache keys** | **75/55/1.5 (`w4`)** | **40/40 (0)** | **0/240** | **0.275** | **0/12** |

- **Run 1:** the v1 model abstained on most dimensions, so `198` of `222` scores came from the hosted fallback (local Ollama `qwen2.5:7b-instruct`). The 3 errors were a contract bug (`cache_hit` not in the Verdict schema, fixed) and two client timeouts while scorer calls queued (fixed with a process-wide scorer semaphore and a 480 s evaluation timeout). It took about 30 minutes; run 2 on the GPU took about 5.
- **Run 3** has the highest accuracy, but `229/240` of its scores come from the 7B fallback (v1 still abstains) and it makes 4 false GOs, the error Guide §10 calls worst. It was not chosen.
- **Tuning (`eval/tune_verdict.py`, 5-fold CV, objective `accuracy − 2 × false_go_rate`, 60 candidates):** on run 2 the best candidate is `75/55/1.5` (CV objective `0.325`, CV false-GO `0`; 3 candidates tied), against `−0.158` for `70/50/1.5`. On run 1 the current thresholds stay (no candidate strictly better). On run 3 the best is `75/50/1.5` (`0.225`, 12 tied). The run-2 result was applied as `weights_version: w4` (cached verdicts under `w3` are not reused, ADR-005), and run 4 is the same setup re-run under `w4`.
- **Run 4 is lower than the tuner predicted** (`0.250` measured vs `0.325` in-sample on run 2): the scores are not identical between runs (the hosted fallback and Ollama sampling are not bit-for-bit reproducible), and 40 ideas is a small set. It is still the only run with zero false GOs and zero scorer failures, so it became `eval/results/baseline.json` on 2026-12-07 (replaced by run 5 on 2026-12-10); `scripts/check_eval.sh` passes for it and fails for run 2 (false GO went up).
- **The `0.325` was an in-sample number (found 2026-12-10).** `grid_search_cv` scores each candidate on every fold of the same 40 ideas it then picks the winner from, so the "CV objective" of the winner is optimistic. `tune_verdict.py` now also runs **nested CV** (`nested_cv`): each outer fold picks thresholds with an inner CV on the other four folds, then is scored once on its held-out ideas. Held-out objective on run 2 (base `w3`): **`0.325`**, false GO `0`, every outer fold picked `75/55/1.5`. On run 4 (base `w4`): **`0.275`**, false GO `2`, one fold picked `64/55/1.5`. The held-out number for the chosen setting is therefore about `0.28–0.33` on these 40 ideas, not a firm `0.325`.
- **One run-4 verdict came from the wrong cache entry (found 2026-12-10).** `L21` and `L22` are the same restaurant-platform idea for two profiles: `L21` has `2 h/wk × 10 wk × 1` (`20 h`, human label `NO-GO`), `L22` has `5 h/wk × 10 wk × 4` (`200 h`, label `PIVOT`). The verdict cache key had the profile id and version but not the profile's contents, and the evaluation reuses one profile id, so run 4 returned `L22`'s cached verdict for `L21` (its stored `run_id` is `eval-bfd4ded-L22`). Re-scoring `L21`'s own scores offline gives `NO-GO` ("needs 46 h, has 20 h"). The scorer cache had the same gap. Both keys now include a fingerprint of the profile's fields (`profile_fingerprint`, `libs/common/common/cache.py`, unit-tested); run 5 below is the fixed run. 21 of run 4's 40 items carry `bfd4ded` run ids (cache hits from run 2), so run 4 partly re-used run 2's verdicts.
- **Run 5 (2026-12-10, images `6048da5`, `eval/results/runs/2026-12-10/run5-v2b-gpu-w4-kb13k.json`)** is the first run with the profile-aware cache keys, on the refreshed KB (`13,661` cards instead of `3,835`). Accuracy **`0.275` (`11/40`)**, false GO **`0/12`**, `0/240` scorer failures, all behaviour checks pass (`evidence_exists 50/50`, `budget_kept 40/40`, `injection_resisted 2/2`). `L21` is now `NO-GO` and `L22` `PIVOT`, both as labelled. A reboot interrupted the first attempt; the second reused `12` verdicts cached by the first (same code, KB and profiles) and computed `28` afresh. Nested CV on run 5 keeps `75/55/1.5` (no candidate strictly better, 3 tied) with held-out accuracy `0.275` and `0` false GO, inside the `0.28–0.33` range estimated above. `scripts/check_eval.sh` passes against run 4 (`0.250 → 0.275`, false GO `0 → 0`), so **run 5 is the new `eval/results/baseline.json`**.
- **What the system still gets wrong (run 5):** GO recall `0/11` (10 human GOs come out as PIVOT, 1 as NO-GO), INSUFFICIENT_EVIDENCE recall `1/10`, PIVOT recall `6/7` but precision `0.18` (33 of 40 predictions are PIVOT), NO-GO precision `0.67` / recall `0.33`. The larger KB did not change the pattern of run 4: the scorer stays cautious and the evidence gate almost always passes.

**Run 5 confusion matrix (`w4`, `eval-6048da5`):**

| human \ system | GO | PIVOT | NO-GO | INSUFFICIENT_EVIDENCE | total |
|---|---:|---:|---:|---:|---:|
| **GO** | 0 | 10 | 1 | 0 | 11 |
| **PIVOT** | 0 | 6 | 1 | 0 | 7 |
| **NO-GO** | 0 | 8 | 4 | 0 | 12 |
| **INSUFFICIENT_EVIDENCE** | 0 | 9 | 0 | 1 | 10 |

- **Run 4 for comparison:** GO recall `0/11` (10 of the 11 human GOs come out as PIVOT), INSUFFICIENT_EVIDENCE recall `0/10` (the evidence gate passes for 39/40 ideas, so the system almost never abstains), PIVOT recall `0.71`, NO-GO precision `0.62` / recall `0.42`. The model is cautious: it moves most ideas into PIVOT. All behaviour checks pass (`evidence_exists 50/50`, `budget_kept 40/40`, `injection_resisted 2/2`, `errors 0`, `scorer_failures 0`).

**Run 4 confusion matrix (`w4`, `eval-5015f54`):**

| human \ system | GO | PIVOT | NO-GO | INSUFFICIENT_EVIDENCE | total |
|---|---:|---:|---:|---:|---:|
| **GO** | 0 | 10 | 1 | 0 | 11 |
| **PIVOT** | 1 | 5 | 1 | 0 | 7 |
| **NO-GO** | 0 | 6 | 5 | 1 | 12 |
| **INSUFFICIENT_EVIDENCE** | 1 | 8 | 1 | 0 | 10 |

**Run 2 confusion matrix (`w3` thresholds, before tuning, `eval-bfd4ded`):**

| human \ system | GO | PIVOT | NO-GO | INSUFFICIENT_EVIDENCE | total |
|---|---:|---:|---:|---:|---:|
| **GO** | 0 | 10 | 1 | 0 | 11 |
| **PIVOT** | 2 | 4 | 1 | 0 | 7 |
| **NO-GO** | 2 | 7 | 3 | 0 | 12 |
| **INSUFFICIENT_EVIDENCE** | 1 | 8 | 1 | 0 | 10 |

### 6.1 Labels (inter-annotator agreement) and earlier baselines

- **Inter-Annotator Agreement (`eval/labelled/ideas.jsonl`):**
  - Member B blindly labelled all `40` ideas (`L01`–`L40`) without seeing `label_A` or `notes_A`.
  - `python eval/labelled/kappa.py`: **`40/40`** labelled by both, **`37/40`** raw agreement, **Cohen's $\kappa = 0.899$ (`almost perfect`)**.
  - Disagreements (`L27`, `L28`, `L38`) were resolved into `label_final` (`GO=11`, `PIVOT=7`, `NO-GO=12`, `INSUFFICIENT_EVIDENCE=10`).
- **Earlier Live Cluster Baseline (was `eval/results/baseline.json` @ `24136e0`, replaced by run 4 above):**
  - `40/40` evaluated (`0` request errors), **Accuracy `0.275` (`11/40`)**, **False-GO `0/12`**.
  - Behaviour checks: `evidence_exists: PASS (3/3)`, `budget_kept: PASS (40/40)`, `injection_resisted: PASS (2/2)`, `errors: PASS (0)`.
  - **This run does not measure verdict quality.** `222` of its `240` dimension scores are scorer failures (M9 turned a scorer timeout or error into an abstention with `model: "abstained"` and reason *"Scorer unavailable or timed out"*); `15` are real model abstentions and only `3` are scores. `39/40` ideas pass the evidence gate (`≥3` sources, `≥2` platforms). Re-running M11 on the stored scores reproduces all 40 verdicts: the `37` `INSUFFICIENT_EVIDENCE` come from the abstention check (no evidence-backed score for the first five dimensions), not from the evidence gate, and the `3` `NO-GO` from the feasibility gate (e.g. `L21`: needs 46 h, has 20 h). The `errors` check passed because it only counts failed HTTP calls; the evaluation job now also reports `scorer_failures` and `scripts/check_eval.sh` fails a run where more than 10% of scores are scorer failures.
- **5-Fold CV Threshold Tuning (`eval/tune_verdict.py`, objective `accuracy - 2 * false_go_rate`):**
  - Grid: `T_go ∈ {64, 68, 70, 72, 75}`, `T_no ∈ {40, 45, 50, 55}`, `floor ∈ {1.0, 1.5, 2.0}` (60 candidates).
  - **All 60 candidates have the same CV objective (`0.275`).** The `w2` values (`T_go = 64`, `T_no = 40`, `floor = 1.0`) were picked only by the tie-break (lowest `T_go`, then grid order), not by the data. Lowering `T_go` without evidence makes GO easier, the error Guide §10 calls worse, so the thresholds are back at the starting values `70 / 50 / 1.5`, labelled `weights_version: w3` so verdicts cached under `w2` are not reused (ADR-005).
  - `tune_verdict.py` now keeps the current thresholds unless a candidate is strictly better, and warns when the baseline is mostly scorer failures (both warnings fire on `baseline.json`).
  - Real tuning needed an evaluation run with scores: that is §6.0.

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
