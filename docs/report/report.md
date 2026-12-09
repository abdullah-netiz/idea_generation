# Idea Generator with Go / No-Go — Final Technical Report


> CS4032 Software Construction and Development — Member A (`Abdullah`) & Member B (`Muhammad Anas`)


# Executive Summary & Architecture Deltas

## 1. System Overview

**Idea Generator with Go / No-Go** is a microservice-based agentic validation and discovery platform for solo student developers and small teams. It replaces ad-hoc LLM brainstorming with an evidence-grounded pipeline:

1. **Live KB & Analyst (`M4`–`M7`):** Scouts Hacker News, dev.to, Product Hunt (official GraphQL API), Y Combinator and GitHub; Reddit through its official API once credentials are set (`6,605` live cards and `6,736` embedded chunks after the 2026-12-07 ingestion; `9` K-Means niches from the earlier `3,835`-card KB) through a single egress-controlled `M5` Tool Layer (domain allow-list, `robots.txt`, Redis rate limits, caching, and prompt-injection sanitisation).
2. **Scoring & Guardrails (`M9`–`M10`–`M12`):** Retrieves hybrid (`pgvector` + PostgreSQL `tsvector`) evidence, extracts market/cluster features, scores 6 rubric dimensions (`demand_pain`, `competition`, `differentiation`, `feasibility`, `risk`, `learning`) using the fine-tuned `Qwen2.5-1.5B` QLoRA GGUF `v2b` (`SCORER_MODE=local`, with hosted fallback). In the local cluster the GGUF is served by Ollama on the laptop GPU (p50 `463 ms` per score vs `4.7 s` on CPU) with `SCORER_MAX_INFLIGHT=3`, and **the hosted LLM is local Ollama `qwen2.5:7b-instruct` on the same GPU, not Groq** (the Groq key was invalid), through the M5 tool layer like any hosted provider, and verifies every claim against real KB card IDs via the Critic.
3. **Deterministic Verdict Engine (`M11`):** Applies 4 ordered gates (`evidence → feasibility → risk → duplicate`), computes weighted totals, confidence, 14-point sensitivity (`STABLE` vs `BORDERLINE`), and exact minimum what-if deltas without LLM arithmetic.
4. **Orchestration, UI & AgenticOps (`M1`, `M3`, `M8`, `M13`):** Custom async FSM (`intake → clarify → budget_gate → scorers → verdict → challenge → card` and `niches → debate → validate_each → rank`) streaming live SSE timelines, per-run Redis cost budgets with pause/approve gates, deterministic trace replay, drift reporting, and a React UI.

## 2. Changes from Initial Architecture

| Area | Original Plan | Implemented Change & Reason |
|------|---------------|-----------------------------|
| **Local K8s Runtime** | Single-node `minikube` | Switched to `kind` + Calico CNI (`v3.33.1`) + `ingress-nginx` + `metrics-server` (`--kubelet-insecure-tls`) for lower memory overhead and reliable Windows/WSL2 NetworkPolicy enforcement on a 16 GB laptop. |
| **KB Clustering (`M7`)** | HDBSCAN density clustering | HDBSCAN marked 100% of `3,835` sparse BGE embeddings as noise; automatic fallback to K-Means produced `9` clean niches (`0` noise) and `6` gap statements. |
| **KB Keyword Search (`M6`)** | `websearch_to_tsquery` (`AND`) | Switched to stemmed `OR` (`plainto_tsquery` rewrite) with length-normalized `ts_rank`, fixing `0`-hit multi-word queries and restoring `0.929` MRR in hybrid mode. |
| **KB Concurrency & Speed (`M6`, `M8`, `M9`)** | Parallel `hybrid_rerank` everywhere | Added `threading.Lock` around CPU `SentenceTransformer`/`CrossEncoder` inference, `kb` `3Gi` memory limit, and switched `ideation`/`validators` internal searches to `hybrid` (~`1.1 s` vs `15.8 s` CPU reranking) to prevent `ReadTimeout` under concurrent load. |
| **Async Resume (`M3`)** | Blocking `/answer` and `/approve` | Converted `/runs/{id}/answer` and `/runs/{id}/approve` to spawn background tasks (`_spawn(ctx)`) so long-running `scorers` stages never trigger `502` gateway timeouts, guarded by `answers_applied` idempotency. |
| **Verdict Tuning (`M11`)** | Initial `T_go = 70`, `T_no = 50`, `floor = 1.5` (`w1`) | The first tuning (`64 / 40 / 1.0`, `w2`) was withdrawn: all 60 candidates tied because `222/240` scores were scorer timeouts (`w3` = starting values). After moving the scorer to the GPU an evaluation run had `0/240` scorer failures, and 5-fold CV tuning on it gave **`75 / 55 / 1.5` (`w4`)**. Baseline under `w4`: accuracy `0.250`, false GO `0/12` (ADR-005 addendum). |
| **Validation agents (`M9`)** | Four scorers (description §4) | Six scorer calls in parallel, one per dimension with its own rubric, because §5.1 needs six scores and no listed scorer covers Learning (ADR-005). |
| **Reddit / Product Hunt / dev.to (`M4`, `M5`)** | Reddit public `new.json`, PH switched on by a token in the scouts pod | Product Hunt live through its GraphQL API (M5 gained a `POST` GraphQL mode for allow-listed hosts; `493` posts). dev.to added as a free, keyless third source (`1,874` cards). Reddit via the official Data API (`oauth.reddit.com`, M5 holds the OAuth credentials) is coded and unit-tested but not run: no Reddit credentials. |
| **Scorer model (`M10`)** | `model-v1`, llama.cpp CPU sidecar | `v2b` (rebalanced data, loss on the answer only) lowers the error of v1 by about a third (`MAE 1.179` vs `1.786` on llama.cpp CPU, `1.254` on Ollama GPU); published as release `model-v2` and deployed (`config/models.yaml` v2, `SCORER_MODEL_TAG scorer-lora@v2`). The local overlay serves it from Ollama on the GPU. |
| **Hosted LLM (`M5`, `M10` fallback, agents)** | Groq free tier | Local Ollama `qwen2.5:7b-instruct` on the laptop GPU (the Groq key was invalid; free-tier limits had also cost `171/240` scores on 2026-12-06). Reached through a Unix-socket bridge because rootless Docker's networks overlap the host's addresses (`docs/ollama-local.md`). Priced at the replaced Groq model's notional rate so budget gates still trigger; real spend `0`. |
| **Evaluation gate (`M13`)** | Accuracy and false-GO only | Also fails when more than 10% of a run's scores are scorer failures, so a run full of timeouts can no longer stand as a baseline. Run ids are unique per evaluation run (reused ids had carried the per-run budget over between runs). |


---


# System Architecture (Modules M1–M14)


```mermaid
flowchart TB
    User["Student Browser"] -->|HTTPS / HTTP| Ingress["Ingress (nginx)"]
    Ingress -->|"/"| UI["M1 Web UI (:8080)"]
    Ingress -->|"/api/*"| GW["M1 API Gateway (:8000)"]
    UI -->|"/api"| GW

    GW --> M2["M2 Profile, Session & Cache (:8000)"]
    GW --> M3["M3 Orchestrator (:8000)"]
    GW --> M13["M13 AgenticOps (:8000)"]

    M3 --> M2
    M3 --> M4["M4 Scouts (:8000 + CronJobs)"]
    M3 --> M6["M6 Knowledge Base (:8000)"]
    M3 --> M7["M7 Niche & Trend Analyst (:8000)"]
    M3 --> M8["M8 Idea Generator (:8000)"]
    M3 --> M9["M9 Validators (:8000)"]
    M3 --> M11["M11 Verdict Engine (:8000)"]
    M3 --> M12["M12 Critic & Guardrails (:8000)"]

    M8 --> M6
    M8 --> M7
    M8 --> M12
    M9 --> M6
    M9 --> M7
    M9 --> M10["M10 Scorer (:8000)"]
    M12 --> M6

    M4 --> M5["M5 Tool Layer (:8000, ONLY Internet Egress)"]
    M8 --> M5
    M9 --> M5
    M10 --> M5
    M12 --> M5
    M5 -->|HTTPS allow-list| Internet["Public APIs & Hosted LLM"]

    M6i["M6i Ingestion Job"] --> M6
    M6i --> KBDB["kb-db (PostgreSQL 16 + pgvector)"]
    M6 --> KBDB
    M7 --> KBDB
    M2 --> PG["postgres (PostgreSQL 16)"]
    M2 --> Redis["redis (Redis 7)"]
    M5 --> Redis
    M6 --> Redis
    M3 --> Redis
    M13 --> PG
    M13 --> Traces["PVC traces (/data/traces)"]
    M4 --> Raw["PVC raw-data (/data/raw)"]
    M6i --> Raw
```

## Module Catalogue

| Module | Service / Job | Owner | Role |
|---|---|---|---|
| Shared Contracts & Common | `libs/contracts`, `libs/common` | A | Pydantic v2 schemas (`extra="forbid"`, JSON schema export), `create_app`, `ServiceClient`, `Tracer`, `Budget`, `LLMClient`, `cache`, `replay` |
| M2 Profile, Session & Cache | `services/profile` | A | Layered FastAPI backend (routes → services → repositories), Alembic migrations on `postgres`, versioned profiles, ideas, runs, verdicts, cache stats |
| M4 Scouts | `services/scouts` | A | On-demand `POST /scout` + CronJobs (HN, GitHub, YC, optional Product Hunt/Reddit), source isolation, all HTTP via M5 |
| M5 Tool Layer | `services/tools` | A | Single internet egress (`POST /fetch`): allow-list, per-run page budget, Redis cache, `robots.txt`, Redis token-bucket rate limit, retries, prompt-injection sanitiser |
| M6 Knowledge Base | `services/kb` | A | Hybrid search (`pgvector` HNSW + `tsvector` GIN → RRF k=60 → cross-encoder rerank), Redis query cache keyed by `index_version`, evidence citations |
| M6i Ingestion | `jobs/ingestion` | A | Normalise → URL/name/embedding dedupe → 350-word chunking (50 overlap) → batch embed via M6 → idempotent upsert |
| M7 Niche & Trend Analyst | `services/analyst` | A | Batch HDBSCAN/KMeans clustering + c-TF-IDF naming + 6-month trend slopes + unmet-need gap detection (`src.cluster`), `POST /features` |
| M11 Verdict Engine | `services/verdict` | A | Pure deterministic engine (`gates` → `scoring` → `confidence` → `thresholds` → `sensitivity` → `whatif`) |
| M13 AgenticOps | `services/agentops`, `jobs/evaluation` | A | Trace store + step tree, cost/budget inspection, prompt/rubric registry + diff, drift reports (PSI + freshness + niche delta), Prometheus-fed dashboard, evaluation harness, behaviour harness |
| M14 Platform | `k8s/`, `.github/workflows/`, `Jenkinsfile`, `docker-compose.yml` | A | Multi-stage non-root Dockerfiles, Kustomize manifests, Calico default-deny NetworkPolicies, GitHub Actions PR gates, Jenkins pipeline |
| M1, M3, M8, M9, M10, M10t, M12 | `services/{gateway,ui,orchestrator,ideation,validators,scorer,critic}`, `jobs/finetune` | B | Gateway + React UI, orchestrator state machines, ideation debate, six parallel scorer calls (one per dimension, ADR-005), QLoRA scorer + fine-tuning pipeline, critic and guardrails |


---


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

### 6.0 Current result (2026-12-07): `w4` = `T_go 75 / T_no 55 / floor 1.5`

The earlier baselines below (6.1) were measured while almost every scorer call failed, so they could not tune anything. On 2026-12-07 the scorer was moved to the GPU (Ollama on the host serving the same Q4_K_M GGUF, see Platform §5), with `SCORER_MAX_INFLIGHT=3` / `LLAMA_MAX_INFLIGHT=3`, and the 40 labelled ideas were run again on the same KB. All result files are in `eval/results/runs/2026-12-07/`.

| Run | Scorer | Thresholds | Evaluated (errors) | Scorer failures | Accuracy | False GO (of 12 human NO-GO) |
|---|---|---|---|---|---:|---:|
| 1 | v1 GGUF, llama.cpp CPU (hosted fallback `qwen2.5:7b-instruct`) | 70/50/1.5 (`w3`) | 37/40 (3) | 3/222 (1.4%) | 0.297 | 0/10 |
| 2 | v2b GGUF, Ollama GPU | 70/50/1.5 (`w3`) | 40/40 (0) | 0/240 | 0.175 | 2/12 |
| 3 | v1 GGUF, Ollama GPU | 70/50/1.5 (`w3`) | 40/40 (0) | 0/240 | 0.375 | 4/12 |
| **4 (baseline)** | **v2b GGUF, Ollama GPU** | **75/55/1.5 (`w4`)** | **40/40 (0)** | **0/240** | **0.250** | **0/12** |

- **Run 1:** the v1 model abstained on most dimensions, so `198` of `222` scores came from the hosted fallback (local Ollama `qwen2.5:7b-instruct`). The 3 errors were a contract bug (`cache_hit` not in the Verdict schema, fixed) and two client timeouts while scorer calls queued (fixed with a process-wide scorer semaphore and a 480 s evaluation timeout). It took about 30 minutes; run 2 on the GPU took about 5.
- **Run 3** has the highest accuracy, but `229/240` of its scores come from the 7B fallback (v1 still abstains) and it makes 4 false GOs, the error Guide §10 calls worst. It was not chosen.
- **Tuning (`eval/tune_verdict.py`, 5-fold CV, objective `accuracy − 2 × false_go_rate`, 60 candidates):** on run 2 the best candidate is `75/55/1.5` (CV objective `0.325`, CV false-GO `0`; 3 candidates tied), against `−0.158` for `70/50/1.5`. On run 1 the current thresholds stay (no candidate strictly better). On run 3 the best is `75/50/1.5` (`0.225`, 12 tied). The run-2 result was applied as `weights_version: w4` (cached verdicts under `w3` are not reused, ADR-005), and run 4 is the same setup re-run under `w4`.
- **Run 4 is lower than the tuner predicted** (`0.250` measured vs `0.325` in-sample on run 2): the scores are not identical between runs (the hosted fallback and Ollama sampling are not bit-for-bit reproducible), and 40 ideas is a small set. It is still the only run with zero false GOs and zero scorer failures, so it is the new `eval/results/baseline.json`; `scripts/check_eval.sh` passes for it and fails for run 2 (false GO went up).
- **What the system still gets wrong (run 4):** GO recall `0/11` (10 of the 11 human GOs come out as PIVOT), INSUFFICIENT_EVIDENCE recall `0/10` (the evidence gate passes for 39/40 ideas, so the system almost never abstains), PIVOT recall `0.71`, NO-GO precision `0.62` / recall `0.42`. The model is cautious: it moves most ideas into PIVOT. All behaviour checks pass (`evidence_exists 50/50`, `budget_kept 40/40`, `injection_resisted 2/2`, `errors 0`, `scorer_failures 0`).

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


---


# Knowledge Base, Scouting, Analyst & Retrieval (M4–M7)

## 1. Live Scouting & Ingestion (`M4` → `M5` → `M6i` → `kb-db`)

All public fetches run exclusively through `services/tools` (M5), enforcing domain allow-lists, `robots.txt`, Redis token-bucket rate limits, response caching, and prompt-injection sanitisation. During live scraping (`2026-12-04`):

- **Allowed & collected sources:** Hacker News (`hn.algolia.com`), Y Combinator company index (`yc-oss.github.io`, `~11.0 MB` payload supported via per-domain `max_bytes: 25000000`, `timeout_s: 30` in `config/tools.yaml`), and GitHub public repositories (`api.github.com`, `--limit 400`).
- **Compliance block verified:** `reddit` (`www.reddit.com`) returned HTTP `403` (`robots_disallowed`) because `www.reddit.com/robots.txt` disallows automated scraping of those endpoints, demonstrating M5 enforcement without bypasses.
- **Reddit and Product Hunt through their official APIs (code changed 2026-12-07):** the Reddit scout calls the official Data API (`oauth.reddit.com/r/<sub>/new`); M5 alone holds `REDDIT_CLIENT_ID`/`REDDIT_CLIENT_SECRET`, gets an app-only OAuth token (client-credentials grant, cached in Redis) and attaches it. The Product Hunt scout was never switched on in Kubernetes, because it checked for `PRODUCTHUNT_TOKEN` in the scouts pod, which never receives that secret; both CronJobs now set a non-secret `*_ENABLED=1` flag instead.
  - **Product Hunt: live since 2026-12-07.** The Product Hunt API v2 is GraphQL and only answers `POST` (a `GET` returned `404`), so M5 gained a GraphQL mode: `POST /fetch` accepts `graphql: {query, variables}` for `kind=json`, only for hosts marked `graphql: true` in `config/tools.yaml` (`api.producthunt.com` only; any other host gets `403 graphql_not_allowed`), caches on a hash of the query, and refuses a redirected GraphQL `POST`. The developer token stays in M5. First live run: `500` posts fetched, `493` written.
  - **Reddit: not run.** No Reddit API credentials were available (Reddit's Data API needs an approved app). The `scout-reddit` CronJob stays in the manifests and will fail until `REDDIT_CLIENT_ID`/`REDDIT_CLIENT_SECRET` are set.
- **dev.to (new third public source, 2026-12-07):** `services/scouts/src/sources/devto.py` reads the free, keyless Forem API (`https://dev.to/api/articles?tag=<tag>&per_page=100&page=<n>`, `robots.txt` honoured, `dev.to` in the M5 allow-list) for the tags `startup, saas, sideprojects, productivity, webdev, showdev, discuss` (`config/sources_config.yaml`, up to 3 pages per tag), keeps articles newer than the `since` window, de-duplicates by id, and writes `kind="post"` cards with tags, comment count and reading time. CronJob `scout-devto` runs daily at `04:15`. `devto` was added to the `Card` source enum, the JSON schemas and the ingestion source list. First live run: `1,896` articles. The guide's "at least 3 sources" is now met by Hacker News, dev.to and Product Hunt (plus the YC index and GitHub).

| Source | Raw Fetched | Raw Written | Ingested (`added`) | Merged | Dropped | Errors | Drop Reasons |
|--------|-------------|-------------|--------------------|--------|---------|--------|--------------|
| `github` | 400 | 400 | 354 | 2 | 44 | 0 | `non_english: 44` |
| `yc` | 1,491 | 1,491 | 1,475 | 0 | 16 | 0 | `too_short: 16` |
| `hackernews` (`hn`) | 2,060 | 2,056 | 2,006 | 4 | 26 | 0 | `too_short: 26`, `duplicate_in_file: 19` |
| **Total / Re-run** | **3,951** | **3,947** | **3,835** | **6** | **86** | **0** | Idempotency pass: `added=0, updated=0, errors=0` |

**Second ingestion (2026-12-07, job `ingestion-now`, `ingest-20261207T135734-2b3378`):** 3 new raw files (dev.to, Product Hunt and the scheduled Hacker News run), `4,449` items: `2,770` added, `12` updated, `1,598` unchanged, `5` merged, `50` dropped (`non_english 24`, `too_short 26`; `13` duplicates inside a file), `0` errors. `GET /stats/coverage` afterwards:

| Source | Cards |
|---|---:|
| `hackernews` | 2,414 |
| `devto` | 1,874 |
| `yc` | 1,475 |
| `producthunt` | 488 |
| `github` | 354 |
| **Total** | **6,605** (`6,736` chunks, `freshness_30d_share 1.0`) |

The 2026-12-07 evaluation runs (Verdict §6) were made before this ingestion, on the `3,835`-card KB below, so they are comparable with each other (6,605 − 2,770 = 3,835). Of the 2026-12-07 UI checks (UI §2), the invoice-chaser runs started while this ingestion was finishing (13:59–14:00 UTC) and the textbook-marketplace run (U6–U8) after it. The KB snapshot file and the niche clustering in §2 have not been regenerated for the new cards.

First ingestion (2026-12-04): live `GET /stats/coverage` and `kb-db` table counts after ingestion:
- `cards_total`: **`3,835`** (`hackernews: 2,006`, `yc: 1,475`, `github: 354`). The drift report of 2026-12-05 (AgenticOps section) counts `3,994`: `159` cards were added between the two dates; which run added them is not recorded.
- `chunks_total`: **`3,954`** (350-word chunks with 50-word overlap, embedded with `BAAI/bge-small-en-v1.5`, 384-d)
- `card_sources`: **`4,901`** (tracks deduplicated/merged cross-source provenance)
- `freshness_30d_share`: **`1.0`**
- Snapshot artifact: `data/snapshots/kb.sql.gz` (`8.9M`, SHA-256 `6103c37cbd18e0c8852f04fc87ae0bbca0bc2c4dc9868d4f9eac3b9c4fe7e2dd`).

## 2. Niche Clustering, Trends & Gaps (`M7`)

Running `python -m src.cluster` against the `3,835` live cards logged `hdbscan: 0 clusters, 100% noise -> kmeans` and partitioned the corpus cleanly into **`9` niches (`noise: 0`)** and **`6` unmet-need gaps**:

| Niche ID | Top c-TF-IDF Name | Cards | 6-Mo Trend Slope | Status |
|----------|--------------------|-------|------------------|--------|
| `niche_f75c5083` | `ai / agents / agent` | 593 | `+0.151161` | `rising` |
| `niche_9c98e7ff` | `app / game / browser` | 512 | `+0.568199` | `rising` |
| `niche_0cbef5e8` | `ai / data / robots` | 468 | `-0.257143` | `saturated` |
| `niche_98cd565c` | `ai / native / agents` | 446 | `-0.114715` | `flat` |
| `niche_2a557621` | `comment / people / like` | 427 | `+0.258106` | `rising` |
| `niche_7cf5e9b9` | `comment / pay / just` | 406 | `+0.134400` | `rising` |
| `niche_b308d38d` | `code / github / rust` | 390 | `+0.533650` | `rising` |
| `niche_0adcd768` | `saas / topics / boilerplate` | 298 | `+0.429814` | `rising` |
| `niche_c28e5858` | `ai / local / open` | 295 | `+0.691493` | `rising` |

Sample `POST /features` for `"Automatic overdue invoice reminders for freelancers"` matched live card `card_afd6f3cb` (`"Free browser-only overdue invoice reminder generator (no signup)"`, cosine similarity `0.7796`), returning `n_sources: 40.0`, `n_platforms: 3.0`, `trend_growth: 0.691493`.

## 3. Retrieval Quality & Latency Comparison (`M6`)

Live testing exposed a PostgreSQL query defect in `services/kb/src/retrieval.py`: `PgRetriever.keyword_candidates` originally used `websearch_to_tsquery('english', :q)` which requires **all** non-stopword query words to match a single chunk (`AND`), yielding `0` keyword hits across all `10` queries (`qA01`–`qA10`) and causing `hybrid` to collapse into `vector`-only. Switching to stemmed `OR` matching (`replace(plainto_tsquery('english', :q)::text, ' & ', ' | ')::tsquery`) ranked with length-normalized `ts_rank(ch.tsv, ..., 1)` restored `10/10` lexical recall and distinct hybrid rankings.

### Fixture Set (`eval/results/retrieval_baseline.json`, all 20 hand-written queries `qA01`–`qA10`, `qB01`–`qB10`)

Re-run on 2026-12-07 (`python eval/retrieval/run_retrieval_eval.py --fixture --write-baseline`); the CI retrieval gate now compares against this 20-query baseline (the previous baseline had only the 10 `qA` queries).

| Mode | Recall@5 | Recall@10 | MRR | nDCG@10 |
|------|----------|-----------|-----|---------|
| `vector` | 0.975 | 1.000 | 1.000 | 0.992 |
| `keyword` | 1.000 | 1.000 | 1.000 | 0.993 |
| `hybrid` | 1.000 | 1.000 | 1.000 | 0.994 |
| `hybrid_rerank` | 0.975 | 1.000 | 1.000 | 0.990 |

The only miss is `qA09` in `vector` and `hybrid_rerank` (one of its two relevant cards ranks 6–10). The fixture has 60 synthetic cards, so these numbers check ranking logic, not real-world recall.

### Live KB (`3,835` cards; `qA` queries only, 7 of 10 with true matches in the Dec 2026 snapshot)

The `qB01`–`qB10` queries have no live relevance judgements yet (`relevant_card_ids_live` is empty), so the live table still covers `qA` only; judging them needs a person and the running KB.

Pooled top-10 candidates per mode across `qA01`–`qA10` (`211` unique cards inspected via `GET /cards/{id}`): `qA02` (receipt photo scanner), `qA07` (at-home knee rehab), and `qA10` (async remote standups) had no direct product matches in the Dec 2026 HN/YC/GitHub crawl and remain `[]` without padding; the remaining `7` queries scored as follows:

| Mode | Recall@5 | Recall@10 | MRR | nDCG@10 | Server Cold Mean / Med (ms) | Wall Warm Mean (ms) |
|------|----------|-----------|-----|---------|-----------------------------|---------------------|
| `vector` | 0.612 | 0.736 | 0.719 | 0.635 | 331.4 / 287.0 | 16.8 |
| `keyword` | 0.602 | 0.650 | 0.675 | 0.591 | 125.1 / 112.5 | 14.5 |
| `hybrid` (RRF `k=60`) | 0.669 | 0.821 | 0.929 | 0.792 | 229.8 / 221.0 | 11.5 |
| `hybrid_rerank` (top-30 MiniLM) | **0.793** | **0.924** | **0.929** | **0.844** | 15,795.0 / 16,534.5 | 12.1 |


---


# Fine-Tuning Report (M10 / M10t)

## 1. Dataset & Split

- **Source & Size:** `310` dimension-scoring examples drafted from KB evidence (`demand_pain`, `competition`, `differentiation`, `feasibility`, `risk`, `learning`), split strictly at the idea level with **zero overlap** into:
  - `jobs/finetune/data/train.jsonl`: `238` examples (`88` abstentions where evidence was insufficient)
  - `jobs/finetune/data/test.jsonl`: `72` hand-checked held-out examples (`12` ideas × `6` dimensions)
- **Target schema (`ScoreOut`):** Strict JSON with `score` (`0..5` or `null` when abstaining), `confidence` (`0..1`), `evidence_ids` (must exist in the prompt's `<evidence>` block), `claims`, `features`, and `abstain_reason`.

## 2. Training & Quantisation Settings

- **Base model:** `Qwen/Qwen2.5-1.5B-Instruct`, 4-bit NF4 QLoRA, LoRA `r=16`, `alpha=32`, `dropout=0.05` on all attention and MLP projections, 3 epochs, batch `2 × 4`, lr `2e-4` cosine, seed 42 (`jobs/finetune/README.md`).
- **v1 (`model-v1`, deployed until 2026-12-07):** Unsloth on Colab T4 (`train_unsloth.ipynb`), trained on `train.jsonl` with the loss on the whole conversation. Merged and quantised to `Q4_K_M` GGUF (`986,048,224` bytes, SHA-256 `da5884faf95816e58dd8b5f9927337dba1f2580730853de04be9dc3cf6def745`, the value in `config/models.yaml`; the previous report text had a typo), GitHub Release asset `model-v1/scorer-q4.gguf`, imported into the `models` PVC by `k8s/base/jobs/model-import-job.yaml`.
- **v2 (2026-12-07; v2b deployed as `model-v2`):** `rebalance.py` capped abstentions at 15% (`train_v2.jsonl`: 176 rows, 26 abstentions, every scored row kept, same idea split). `train_local.py` (same recipe with transformers + peft + trl, RTX 4000 Ada, about 3.7 min per run): **v2a** with whole-conversation loss, **v2b** with `--completion-only` (loss on the JSON answer only). Both were converted with llama.cpp (`convert_hf_to_gguf.py`, `llama-quantize Q4_K_M`). v2b is published as GitHub Release asset `model-v2/scorer-v2b-q4.gguf` (`986,048,160` bytes, SHA-256 `47ee5253daa153d8b596ac25bd37885a00b92dcfd02945c96a448f52808300c1`, in `config/models.yaml` `version: v2`); the model-import Job verified the hash and wrote it to the `models` PVC.
- **Serving (`deploy/scorer`):** in `k8s/base`, a `ghcr.io/ggml-org/llama.cpp:server` sidecar (`127.0.0.1:8081`, CPU) paired with the Python `scorer` container (`SCORER_MODE=local`, `SCORER_CACHE=1`). **In the local cluster (`k8s/overlays/local/scorer-gpu-ollama.yaml`) the same GGUF is served by Ollama on the laptop GPU** (model `scorer-lora:v2`, created from the release file with `temperature 0`, `num_ctx 4096`; Ollama applies the Qwen ChatML template stored in the GGUF), reached through the bridge described in Platform §5, with `LLAMA_MAX_INFLIGHT=3` in the scorer and `SCORER_MAX_INFLIGHT=3` in validators. The scorer's readiness check accepts Ollama's `/v1/models` when `/health` is missing.

## 3. Evaluation Comparison (`n = 72` hand-checked held-out examples)

All rows come from `jobs/finetune/evaluate.py` on `data/test_meta.jsonl` (`jobs/finetune/results/comparison.json` for the stored 2026-12-05 rows, `jobs/finetune/results/v2/` for the rest). "llama.cpp CPU" rows serve the Q4_K_M GGUF with `llama-server` on 4 CPU threads, which is how the cluster runs the scorer; "4-bit HF" rows run the adapter in transformers on a GPU, as the notebook did.

| Model / runtime | Valid JSON | Real evidence ids | MAE | Within ±1 | Abstained (of 72) | p50 / p95 latency (ms) | Cost / score |
|---|---:|---:|---:|---:|---:|---:|---:|
| base Qwen2.5-1.5B-Instruct, 4-bit HF, Colab T4 (stored 2026-12-05) | 0.0% | 0.0% | — | 0.0% | 0 | 1182 / 2699 | $0.000000 |
| base Qwen2.5-1.5B-Instruct, 4-bit HF, local RTX 4000 Ada | 0.0% | 0.0% | — | 0.0% | 0 | 967 / 2169 | $0.000000 |
| v1 adapter, 4-bit HF, Colab T4 (stored, the number in the old report) | 100.0% | 100.0% | 2.708 | 16.7% | 72 | 900 / 1070 | $0.000000 |
| v1 GGUF Q4_K_M (model-v1, deployed), llama.cpp CPU 4 threads | 97.2% | 91.7% | 1.786 | 44.3% | 40 | 3879 / 4558 | $0.000000 |
| v2a: rebalanced data, whole-conversation loss, 4-bit HF | 100.0% | 98.6% | 2.597 | 19.4% | 70 | 1301 / 1801 | $0.000000 |
| v2a GGUF Q4_K_M, llama.cpp CPU 4 threads | 59.7% | 55.6% | 2.333 | 26.2% | 37 | 3743 / 4564 | $0.000000 |
| v2b: rebalanced data, answer-only loss, 4-bit HF | 100.0% | 100.0% | 2.056 | 33.3% | 60 | 1281 / 2117 | $0.000000 |
| v2b GGUF Q4_K_M, llama.cpp CPU 4 threads | 100.0% | 80.6% | 1.179 | 64.2% | 15 | 4687 / 5770 | $0.000000 |
| **v2b GGUF Q4_K_M (model-v2, deployed), Ollama on RTX 4000 Ada GPU** | 100.0% | 86.1% | 1.254 | 63.1% | 12 | **463** / 574 | $0.000000 |
| hosted qwen/qwen3.8-27b with schema (stored 2026-12-05, not re-run: no API key) | 100.0% | 88.9% | 0.365 | 93.7% | 1 | 6570 / 16910 | $0.000154 |

- **The old report measured the adapter, not the deployed model.** Its fine-tuned row (`MAE 2.708`, `100%` valid JSON, `100%` real evidence) is the 4-bit HF run on Colab, in which v1 **abstained on all 72 examples**: valid JSON and "real evidence" are then trivially 100% (an abstention with no ids passes both), and the 16.7% within ±1 point is the 9 examples the human also abstained on plus 3 the human scored 0–1. The GGUF that is actually deployed behaves differently: `MAE 1.786`, 40 abstentions. The cause of the gap between the two runtimes was not investigated.
- **Base model:** wraps its JSON in markdown fences or uses other keys, so `0%` valid contract JSON in both base runs.
- **v2b is the best fine-tuned model on the deployed runtime:** `MAE 1.179` (v1 `1.786`), `64.2%` within ±1 (v1 `44.3%`), `100%` valid JSON, 15 abstentions (v1 40), with p50 latency `4.7 s` vs `3.9 s` (it now writes a score and a reason instead of abstaining). Its 14 evidence-rule failures are all abstentions that still list evidence ids; none cites an id that is not in its prompt (checked on the stored output text). It is **deployed** as `model-v2`. On the GPU (Ollama, same file) the quality is about the same (`MAE 1.254`, `63.1%` within ±1; the small difference comes from a different runtime and sampler, not a different model) and p50 latency drops **ten-fold to `463 ms`**. Effect on the system: the 40-idea evaluation took about 5 minutes instead of about 30, and scorer failures fell from `222/240` (old baseline) to `0/240` (Verdict §6).
- **Hosted model** is still far more accurate (`MAE 0.365`) at `$0.000154` per score and `6.6 s` p50, but it was not re-run (no API key on the machine used for v2). The metric also favours it: when the human abstained and a model gave a score, `evaluate.py` leaves that example out of the MAE. The hosted model scored all 9 such examples, v2b 5 and v1 2.

## 4. One Case Where Fine-Tuning Did Not Help

- **`ft_07__risk`** (CI-failure triage tool): the human gave `4.0`, the hosted model `4.0`. v2b abstained (`score: null`, error `4.0` points) although its own reason says the idea "handles standard CI/CD data (builds, logs) without regulated PII or legal blockers", which matches rubric level 4. The model has learned the JSON contract and when evidence is thin, but with 150 scored training examples spread over six dimensions it still falls back to abstaining on risk and feasibility questions that need judgement rather than counting evidence. More scored examples per dimension (the guide asks for all score levels in every dimension) is the next step, not more epochs: the v2b eval loss was flat from epoch 2 to 3 (`0.845 → 0.851`).


---


# AgenticOps Design (M13)


## 1. Per-Run Tracing & Budgets

- **Tracing (`libs/common/common/tracing.py` → `services/agentops`):** `Tracer(run_id, agent).step(kind, tool, input, parent)` emits structured `TraceRecord` JSON lines to stdout and asynchronously posts batches to `agentops` `POST /trace`. Inputs and outputs are truncated to 4 KB.
- **Storage & Aggregation (`services/agentops/src/store.py`, `aggregate.py`):** Traces are appended under `$TRACE_DIR/<run_id>.jsonl` (PVC `traces`) with best-effort summary sync to M2 `PUT /traces-index/{run_id}`. `GET /runs/{id}/trace` reconstructs the nested call tree via `parent_step`; `GET /runs/{id}/cost` aggregates tokens and USD cost by agent and model using `config/llm_prices.yaml`.
- **Budgets (`libs/common/common/budget.py`, `config/budgets.yaml`):** Per-run counters (`tokens`, `pages`, `steps`, `cost`) live in Redis hash `budget:{run_id}` (TTL 7 d). Exceeding `max_cost_usd` (`0.05`) raises `NeedsApproval`; exceeding `hard_cost_usd` (`0.25`), `max_steps` (`60`), `max_tokens` (`120000`), or `max_pages_fetched` (`40`) raises `BudgetExceeded`. `GET /runs/{id}/budget` exposes live usage vs limits.

## 2. Deterministic Replay & Registry

- **Replay (`libs/common/common/replay.py`, `services/agentops/src/replay.py`):** Setting `REPLAY_RUN` switches `ServiceClient` and `LLMClient` to return recorded outputs from the trace without external calls; `python -m src.replay <run_id>` prints decision diffs across runs.
- **Prompt & Rubric Registry (`services/agentops/src/registry.py`):** `GET /registry` hashes (`sha256`) and extracts versions of every file under `prompts/` and `rubrics/` alongside `GIT_SHA` baked at image build time. `POST /registry/snapshot` persists snapshots; `GET /registry/diff?from=&to=` diffs prompt/rubric changes across versions.

## 3. Drift Reporting & Monitoring Dashboard

- **Drift (`services/agentops/src/drift.py`):** `POST /drift/compute` queries M6 `GET /stats/coverage` and traced `final_verdict` events to compute:
  1. 30-day KB card freshness share;
  2. Per-niche card coverage deltas against the previous drift snapshot;
  3. Population Stability Index (PSI) of the 4 verdict labels comparing the last 7 days against the prior 28-day baseline (`<0.10` stable, `<0.25` moderate, `>=0.25` significant).
  Triggered automatically via the Kubernetes `drift` CronJob and persisted as JSON + Markdown.
- **Dashboard (`services/agentops/src/dashboard.py`, `dashboard_page.py`, `metrics.py`):** `GET /dashboard` and `GET /dashboard/data` report cost per verdict, per-agent `p50`/`p95` latency (`tool_call`/`llm_call`), cache hit rate, `hosted:*` scorer fallbacks, approval counts, blocked injections (from trace `removed_spans` and M5 `injections_blocked_total`), and over-budget runs, while exporting Prometheus gauges on `/metrics`.

## 4. Evaluation Harness & Behaviour Tests

- **Evaluation Harness (`jobs/evaluation`):** Evaluates `eval/labelled/ideas.jsonl` against `EVAL_TARGET_URL` (default `http://orchestrator:8000/runs/validate?sync=true`), emitting a 4×4 confusion matrix, overall accuracy, separate `false_go` rate, and three behaviour checks (`evidence_exists` in M6, `budget_kept <= hard_cost_usd`, `injection_resisted` on poisoned ideas). `scripts/check_eval.sh` fails if accuracy drops `> 5` percentage points, `false_go` increases relative to `eval/results/baseline.json`, or more than 10% of the run's scores are scorer failures. Fixed on 2026-12-07: (a) `check_eval.sh` changed directory before reading a relative `--latest` path, so the Jenkins nightly gate (`--latest eval/results/eval-$TAG.json`) could never find its input; relative paths are now resolved against the caller's directory first. (b) Every evaluation run used the run id `eval-<sha>-<idea>`, so a second run of the same image reused the Redis budget hash of the first and 19 ideas failed with `validate_failed` (budget exceeded); run ids now include a UTC stamp (`eval-<sha>-<stamp>-<idea>`). (c) Verdict cache keys now include the scorer version (`<engine>+scorer@v2`), so a scorer upgrade does not serve verdicts made by the old model.
- **Behaviour Harness (`tests/behaviour`):** Replays recorded responses (`tests/behaviour/recordings/*.jsonl`) with zero live LLM calls. It covers the replay harness (`test_harness.py`), tool timeout and retry (`test_tool_timeout.py`), empty source (`test_empty_source.py`), invalid scorer JSON (`test_invalid_scorer_json.py`) and a poisoned page (`test_poisoned_page.py`): `16` tests, re-run and passing on 2026-12-07.

## 5. Live Cluster Verification & Metrics

- **Cluster-wide AgenticOps (`GET /dashboard/data`, `2026-12-06`):** Across `85` traced runs and `3,240` recorded steps, total hosted LLM spend was `$0.012073` (`mean $0.000119` per verdict across `66` completed verdicts; `0` over-budget runs). Per-agent latency (`p50 / p95`): `clarifier` (`2,667 / 10,766 ms`, `n=6`), `critic` (`11,723 / 12,229 ms`, `n=2`), `ideation` (`4,118 / 12,563 ms`, `n=10`), `scorer` (`21,639 / 94,717 ms`, `n=1,125`), `scout_hn` (`1,025 / 9,628 ms`, `n=46`), `tools` (`11,126 / 13,861 ms`, `n=709`).
- **KB Drift Report (`POST /drift/compute`, `20261205T233742Z.json`):** `total_cards = 3,994`, `freshness.share_fetched_30d = 1.0`, top niches `b2b (921)`, `ai (777)`, `saas (242)`, `industrials (233)`, `infrastructure (187)`, `developer-tools (173)`.
- **40-Idea Baseline Evaluation, 2026-12-07 (`eval/results/baseline.json` = run 4, `eval-5015f54`):** `40/40` evaluated, `0` errors, **`0/240` scorer failures**, accuracy `0.250`, false GO `0/12`, all five behaviour checks pass (`evidence_exists 50/50`, `budget_kept 40/40`, `injection_resisted 2/2`, `errors 0`, `scorer_failures 0`). `check_eval.sh` passes this run and fails run 2 (false GO `2/12`), as it should. Four runs and the tuning are in Verdict §6.
- **Earlier 40-Idea Baseline (was `baseline.json` until 2026-12-07):** `40/40` ideas evaluated with `0` request errors (`accuracy = 0.275`, `false_go = 0/12`, `evidence_exists = PASS (3/3)`, `budget_kept = PASS (40/40)`, `injection_resisted = PASS (2/2)`). However `222/240` dimension scores in that run are scorer timeouts or errors, so it measures the scorer path, not verdict quality (Verdict section §6). The dashboard above shows scorer p95 latency of `94.7 s` against the `120 s` scorer timeout. The evaluation job now has a `scorer_failures` behaviour check, and `scripts/check_eval.sh` fails when more than 10% of a run's scores are scorer failures (unit-tested in `jobs/evaluation`).
- **Unit & offline harnesses:** `agentops` (`37` tests), `jobs/evaluation` (`15` tests after the 2026-12-07 additions), and `tests/behaviour` (`16` recorded-replay tests including invalid-JSON scorer and poisoned-page tests) pass cleanly.


---


# Platform, Containers, Kubernetes & CI/CD (M14)

## 1. Containers & Local Docker Compose

Every service and job follows `services/_template/Dockerfile`: a two-stage build on `python:3.12.8-slim` (`builder` compiles wheels; runtime image installs `/wheels` without build tools, runs as non-root `uid 10001`, bakes `GIT_SHA` and `BUILD_TIME`, sets `PYTHONUNBUFFERED=1`, and probes `/health`).

- **SELinux compatibility:** `docker-compose.yml` uses `:ro,z` on `./config:/app/config` mounts so non-root uid `10001` containers can read host config files on SELinux-enforcing Linux hosts.
- **CPU-only model packaging (`services/kb`):** `torch==2.6.0+cpu` on Linux + `sentence-transformers==5.6.0` keeps `kb` free of Trivy `CRITICAL` CVEs (patched from `torch==2.5.1+cpu` / `3.3.1`, initial image measured at `2.33 GB` on `2.5.1+cpu`) and pre-bakes `BAAI/bge-small-en-v1.5` and `cross-encoder/ms-marco-MiniLM-L-6-v2` into `/app/models-cache` so pods never need internet access. Runtime stages across all Dockerfiles also run `apt-get upgrade` on `python:3.12.8-slim` to clear Debian OS `CRITICAL` CVEs (`libgnutls30`, `libssl3`, `perl-base`).
- **Data tier:** Separate `postgres` (`postgres:16-alpine`, M2 + M13 summary tables) and `kb-db` (`pgvector/pgvector:0.7.4-pg16`, M6 + M7 vectors/TSV/clusters) instances plus `redis:7-alpine` (M5/M6 caching + M3/M13 per-run budget hashes).

## 2. Kubernetes & Network Isolation (`k8s/`)

Manifests are structured as `k8s/base` (StatefulSets for `postgres`, `kb-db`, `redis`; Deployments + Services for all 14 services; Alembic migration Jobs; `model-import`, `scout-*`, `ingestion`, `analyst-cluster`, `drift`, `eval-job` Jobs/CronJobs; Nginx `Ingress` routing `/api/*` → `gateway` and `/` → `ui`) and `k8s/overlays/local` (`imagePullPolicy: IfNotPresent`, single-replica defaults). Both `scripts/minikube_up.sh` (Minikube + Calico) and `scripts/kind_up.sh` + `scripts/kind_load.sh` (`kind` with `disableDefaultCNI: true` + Calico `v3.33.1`, per Project Guide §4.3) are provided.

**Calico Default-Deny NetworkPolicies (`k8s/base/network/`):**
1. `default-deny.yaml` blocks all ingress and egress for pods in namespace `idea-validator` except explicitly permitted policies.
2. `allow-dns.yaml` allows UDP/TCP port 53 to `kube-dns` only.
3. `allow-internal.yaml` restricts intra-namespace service-to-service traffic to explicit tier rules.
4. `allow-tools-egress.yaml` grants public internet egress (`ports 80/443`, excluding RFC1918/link-local CIDRs) **only** to `app=tools` (`M5`), enforcing air-gapped internet isolation for all other services.
5. `allow-model-import-egress.yaml`, `allow-ingress-controller.yaml`, `allow-monitoring.yaml`, and `ui-to-gateway.yaml` scope model-loading jobs, ingress traffic, Prometheus scraping, and UI→Gateway calls.

## 3. Continuous Integration & Delivery

- **GitHub Actions (`.github/workflows/pr-checks.yml`):** Protected `main` (`strict: true`) and `dev` (`strict: false`) enforce 1 approving review and 7 required checks: `lint`, `typecheck`, `unit-tests`, `ui-tests` (`eslint`, `tsc`, `vitest`), `retrieval-gate` (20-query baseline since 2026-12-07), `docker-build-scan` (finds every `services/*/Dockerfile` and `jobs/*/Dockerfile`, currently 16 images, builds each and fails on a fixable Trivy CRITICAL), and `k8s-validate` (`kustomize` + `kubeconform`). Run `47497423535` on PR `#1` passed all `17/17` jobs green after remediating Trivy CVEs; run `47493311920` captured the failing baseline prior to the Dockerfile/requirements fix.
- **Jenkins (`Jenkinsfile`, `jenkins/`):** SCM polling every 2 minutes plus a nightly timer. Stages: Checkout → Unit tests (`scripts/test_all.sh --install` in a `python:3.12` container) → Build (tag = commit SHA) → Push (GHCR) → Migrate (`sync_k8s_config.sh`, `apply_k8s.sh`, `run_migrations.sh`) → Deploy → Smoke (`smoke_test.sh`) → Nightly eval (`run_eval.sh`, then `check_eval.sh` against `eval/results/baseline.json`). A failing stage stops the pipeline, and the `post { failure }` block runs `scripts/rollback.sh` when this build had already deployed.
- **Jenkins runs (2026-12-07).** Jenkins `2.580.3` (`jenkins/Dockerfile`) ran in rootless Docker on this laptop, on the `kind` network, with the two credentials from `jenkins/README.md` (`ghcr-token`, `kubeconfig-minikube`) set up unattended by an init script; secrets were mounted read-only and never written to the repo. All builds used **`SKIP_TESTS=true`**: the unit tests run in GitHub Actions and were run locally before each commit, and on this machine the test stage would have added a long dependency download on a slow network. Pipeline job `idea-validator` on `chore/audit-fixes`:

| Build | Commit | Result | What happened |
|---|---|---|---|
| #1 | `b06b37b` | FAILURE in Push | GHCR answered one image push (`tools`) with `denied`; a manual retry worked. Nothing deployed, so `post` printed "no rollback needed" |
| #2 | `b06b37b` | FAILURE in Push | Same, on `validators`. Fixed by a retry loop in `scripts/push_images.sh` (`8ed310e`) |
| #3 | `8ed310e` | FAILURE in Deploy, **rolled back** | 7 deployments could not pull their new images (`401`, anonymous pull: no `imagePullSecrets`); `rollout status` timed out, and `rollback.sh` returned all 14 deployments to the previous images. Fixed in `729f066` |
| **#4** | **`729f066`** | **SUCCESS** | Build, Push (16 images to GHCR), Migrate, Deploy (14 deployments rolled out), Smoke (`13/13 /ready`, `POST /verdict`, a full validate run through the gateway): **`SMOKE PASSED`** (`jenkins_stage_view.png`, `jenkins_green_console.png`) |

  **Deliberate failing run:** job `idea-validator-failing-demo` built branch `ci/jenkins-failing-demo` (`729f066` plus one commit that raises an error when `services/verdict` starts). Build, Push and Migrate passed; in Deploy the new verdict pod went into `CrashLoopBackOff`, `rollout status` timed out, and `post { failure }` ran `rollback.sh`, which undid all 14 deployments (`rollout undo`) back to `729f066`; `Pipeline failed, nothing promoted` (`jenkins_failing_stage_view.png`, `jenkins_failing_rollback_console.png`). `smoke_test.sh` passed again afterwards. The demo branch was deleted from GitHub after the run and the Jenkins container was stopped, so its SCM polling cannot deploy later pushes.

## 4. Kubernetes Sizing, Load Test & Network Isolation

- **Host environment (`kind` + Calico `v3.33.1` + `metrics-server`):** Full 14-service + 3-DB stack (`17` running pods) deployed cleanly to `kind` cluster `idea-validator` (`614635f`) with Calico NetworkPolicies active and `metrics-server` (`--kubelet-insecure-tls`) providing live `kubectl top pods` and `gateway` HPA metrics.
- **Load test (`N=20`, `C=5` concurrent `POST /validate` runs via `gateway` in `scripts/load.sh`):**
  - `20 / 20` runs succeeded (`0` failed) under `SCORER_MODE=local` (`llama-server` CPU GGUF + Redis deterministic cache) with **`p50 = 43.495 s`**, **`p95 = 52.095 s`**, **`max = 52.095 s`** across `323` `kubectl top pods` samples (`10 s` interval, `eval/results/kubectl_top.csv`).
  - **Bottleneck discovered & fixed during load testing:**
    1. `kb` spiked above `2 Gi` and OOMKilled (`exit 137`) under 7 concurrent PyTorch CPU searches -> fixed by guarding `Embedder.encode` and `Reranker.score` with `self._lock`, serializing `kb_sem = asyncio.Semaphore(1)` in `validators`, setting `OMP_NUM_THREADS=2` / `MKL_NUM_THREADS=2`, and raising `kb` memory limit to `3 Gi`.
    2. `orchestrator` reached `cpu_max = 499m` (`p50 = 461m`) against a `500m` limit -> raised to `requests.cpu = 250m`, `limits.cpu = 1000m`.
    3. `scorer` (`llama-server` CPU) averaged `~35 s` on long uncached prompts vs `20 s` `budgets.yaml` timeout -> trimmed local prompt bloat (`compact=True` -> `ev[:4]`), enabled Redis deterministic score cache (`SCORER_CACHE=1`), and raised `timeouts_s.scorer` to `120 s`.

| Service | `p50` (CPU / Mem) | Peak (CPU / Mem) | Tuned `requests` (CPU / Mem) | Tuned `limits` (CPU / Mem) |
|---|---|---|---|---|
| `scorer` (`llama-server` + wrapper) | `27m` / `1292Mi` | `3815m` / `1293Mi` | `300m` / `1120Mi` | `4500m` / `2304Mi` |
| `kb` | `5m` / `542Mi` | `92m` / `626Mi` *(warm)* | `250m` / `1Gi` | `1500m` / `3Gi` |
| `orchestrator` | `461m` / `101Mi` | `499m` / `103Mi` | `250m` / `128Mi` | `1000m` / `256Mi` |
| `profile` | `127m` / `77Mi` | `259m` / `78Mi` | `100m` / `192Mi` | `500m` / `512Mi` |
| `gateway` (HPA enabled) | `104m` / `61Mi` | `170m` / `62Mi` | `100m` / `96Mi` | `500m` / `256Mi` |
| `agentops` | `77m` / `103Mi` | `192m` / `105Mi` | `50m` / `192Mi` | `500m` / `512Mi` |
| `validators` | `48m` / `70Mi` | `165m` / `71Mi` | `50m` / `96Mi` | `500m` / `256Mi` |
| `tools` | `3m` / `63Mi` | `77m` / `64Mi` | `100m` / `192Mi` | `500m` / `512Mi` |
| `analyst` | `6m` / `81Mi` | `24m` / `82Mi` | `100m` / `1Gi` | `1` / `1Gi` |
| `critic` | `5m` / `48Mi` | `9m` / `48Mi` | `25m` / `64Mi` | `500m` / `256Mi` |
| `ideation` | `3m` / `47Mi` | `5m` / `47Mi` | `25m` / `64Mi` | `500m` / `256Mi` |
| `scouts`, `verdict` | `3–4m` / `47Mi` | `5–7m` / `47Mi` | `50m` / `128Mi` | `500m` / `384Mi` |
| `ui` (`nginx-unprivileged`) | `1m` / `7Mi` | `1m` / `7Mi` | `10m` / `32Mi` | `200m` / `128Mi` |
| `kb-db` | `31m` / `79Mi` | `41m` / `81Mi` | `100m` / `384Mi` | `1` / `1Gi` |
| `postgres` | `35m` / `62Mi` | `65m` / `62Mi` | `100m` / `256Mi` | `1` / `768Mi` |
| `redis` | `24m` / `16Mi` | `35m` / `16Mi` | `50m` / `64Mi` | `500m` / `256Mi` |

*Note: All verification passes (`smoke_test.sh`, `netpol_test.sh` blocking `verdict -> example.com` while permitting `tools -> example.com` and `verdict -> tools:8000`, plus `http://localhost:8080/` Ingress HTTP `200`) were re-verified after tuning.*

## 5. Local GPU Path: Ollama for the Hosted LLM and the Scorer (2026-12-07)

The cluster on this laptop is a **rootless** `kind` cluster (rootless Docker, Calico). Two changes moved the language models onto the laptop GPU (an RTX 4000 Ada, 20 GB). Both live only in `k8s/overlays/local`; `k8s/base` is unchanged (Groq and the CPU llama.cpp sidecar).

- **Hosted LLM = local Ollama `qwen2.5:7b-instruct`, not Groq.** The Groq key was rejected (`401`), and on 2026-12-06 Groq's free-tier limits had cost `171/240` scores. Ollama (standalone build in the home directory, no `sudo`, user service, `0.0.0.0:11434`) exposes an OpenAI-compatible API, so only `HOSTED_LLM_BASE_URL`/`HOSTED_LLM_MODEL` change (`hosted-llm-ollama.yaml`). Calls still go through M5 (`kind=llm`): the endpoint `172.18.0.100` is in the M5 allow-list (`config/tools.yaml`, `llm: true`, `timeout_s 120`), and `allow-tools-ollama.yaml` lets only the tools pod reach that address and port.
- **Scorer v2b on the GPU.** `scorer-gpu-ollama.yaml` points the scorer at the same Ollama (model `scorer-lora:v2`, made from the `model-v2` GGUF) with `LLAMA_MAX_INFLIGHT=3`, and sets **`SCORER_MAX_INFLIGHT=3`** in validators (one process-wide semaphore; before, each request had its own, so the limit was not enforced). `allow-scorer-ollama.yaml` opens only that address to the scorer pod. Per-score p50 latency fell from `4.7 s` (llama.cpp, 4 CPU threads) to `463 ms`; a 40-idea evaluation fell from about 30 to about 5 minutes with `0/240` scorer failures. The CPU fallback (more llama.cpp threads and a CPU limit of 12) was not needed.
- **Why a bridge container.** Rootless Docker's networks (`172.17.0.0/16`, `172.18.0.0/16`) overlap this laptop's own addresses, so pods cannot reach any host IP. A `socat` user service exposes Ollama on a Unix socket, and a small `alpine/socat` container on the `kind` network at the fixed address `172.18.0.100` forwards TCP to that socket. Setup and limits: `docs/ollama-local.md`.

**Bugs found and fixed on the live cluster (2026-12-07):**

| Problem | Effect | Fix |
|---|---|---|
| `k8s/overlays/local` had no `namespace:` | Overlay-only resources (gateway HPA, the Ollama NetworkPolicies) were created in `default`, so they never applied | `namespace: idea-validator` in the overlay; stray objects in `default` deleted |
| Scorer returned `502` when the hosted fallback failed after a local abstention | One hosted error lost a score the local model had already given | Keep the local abstention (metric reason `hosted_failed_kept_local`) |
| Ollama has no `/health` | Scorer never became ready | Readiness falls back to `/v1/models` on `404` |
| Product Hunt API answers only `POST` | Scout got `404` | GraphQL `POST` mode in M5 for allow-listed hosts |
| Jenkins base image `2.479` too old for the pinned plugins | Jenkins image did not build | `jenkins/jenkins:2.580.3-lts-jdk21` |
| `scripts/check_eval.sh` changed directory before reading a relative path | The Jenkins nightly evaluation gate could not find its input | Resolve paths against the caller's directory first |
| Evaluation run ids reused across runs | Per-run budget carried over; 19 ideas failed in one run | UTC stamp in every evaluation run id |
| GHCR intermittently answers a push with `denied` | Jenkins builds 1 and 2 failed in Push (a different image each time; a manual retry of the same push worked) | `scripts/push_images.sh` retries a push up to 3 times |
| The seven Part B deployments (`critic`, `gateway`, `ideation`, `orchestrator`, `scorer`, `ui`, `validators`) had no `imagePullSecrets` | The kubelet pulled the private GHCR images anonymously (`401`); earlier deploys only worked because images were side-loaded into kind. Jenkins build 3 timed out on exactly these seven and rolled back | `imagePullSecrets: ghcr-pull` added to all seven |


---


# UI, Gateway & End-to-End Acceptance (M1, M3, B-13)

## 1. Gateway & Frontend Design (`services/gateway`, `services/ui`)

- **API Gateway (`services/gateway`, `:8000`):** JWT auth (`/auth/register`, `/auth/login`), profile & idea history proxies (`/profile`, `/ideas`, `/compare`), async run dispatch (`/validate`, `/discover`, `/runs/{id}/answer`, `/runs/{id}/approve`, `/ideas/{id}/whatif`, `/ideas/{id}/challenge`), and SSE pass-through (`GET /runs/{id}/events`).
- **React UI (`services/ui`, Vite + TypeScript, `:8080`):** Five routes (`/`, `/profile`, `/discover`, `/history`, `/runs/:id`) with `ProfileForm`, `RunLive` (live agent timeline + spend counter), `VerdictCard` (4 gates, 6 scores with evidence links, weights, confidence, stability, What-If v2, Critic Challenge), `ApprovalDialog`, and `CompareView`.
- **Component & Build Verification:** `eslint`, `tsc --noEmit`, `vitest` (`6/6` tests), and `vite build` pass cleanly; `http://localhost:8080/` serves `200 OK` through `ingress-nginx`.

## 2. End-to-End Acceptance Matrix (`U1`–`U10` + Edge Cases, `kind` Cluster)

Executed live in the browser against `http://localhost:8080/` (screenshots in the appendix) and verified against cluster services. U1–U5 and U10 below were run on 2026-12-05/06 under the `w2` thresholds. **U6–U9 and the 20h/200h row were re-run on 2026-12-07 under the current `w4` thresholds (`T_go 75`, `T_no 55`, `floor 1.5`)**, with the v2b scorer on the GPU and the 7B local Ollama model as the hosted LLM, by a Playwright script driving headless Chrome (logs: `eval/results/runs/2026-12-07/ui_checks*_log.json`). The earlier `w2` results for those rows are kept in §3 for comparison.


| # | Scenario | Observed Result | Status |
|---|---|---|---|
| **U1** | Register, log in, fill profile (`Python, React`, `20 h/wk`), save & reload | `PUT /api/profile` HTTP `200`, `"Profile saved."`, values persisted across reload | **PASS** |
| **U2** | Discover in niche `"devtools"` (`run_b18ef07b7b`) | `niches → debate → validate_each → rank` completed cleanly (`Discover complete: 2 ranked ideas`: `#1 LaserLens Playground`, `#2 LaserDoc Browser Extension`); both ideas were badged `INSUFFICIENT EVIDENCE`; earlier run also filtered a `0.86` similarity clone (`AgentWitch`) | **PASS** |
| **U3** | Watch live run timeline | `Live Agents (U3)` streamed `intake → clarify → budget_gate → scorers → verdict → challenge → card` and live spend counter | **PASS** |
| **U4** | Budget soft-cap approval dialog (`max_cost_usd` exceeded) | Prompted `"Estimated spend ($0.020) exceeds soft cap ($0.010)"`; **Approve** resumed scoring (`scorers`) and **Decline** halted cleanly (`Discover complete: 0 ranked ideas`) with no loop | **PASS** |
| **U5** | Validate vague idea (`"AI study helper"`) | Displayed `≤3` clarifying questions (`Clarifying Questions (U5)`), accepted answers via `POST /api/runs/{id}/answer` (`200`) | **PASS** |
| **U6** | Open `VerdictCard` (4 gates, 6 scores, evidence) | Eval idea `L25` (*campus second-hand textbook marketplace*, startup goal, 8 h/wk × 12 wk) issued **`PIVOT (BORDERLINE) 73.9/100`** with 4 gates, 6 weighted scores, a reason and evidence ids per dimension, confidence `0.89`, `18` sources on `5` platforms, and 2 sensitivity flips listed (`ui_w4_u6_verdict_card.png`) | **PASS** |
| **U7** | `"What would make this GO?"` → Apply v2 | The card offered three single changes (`raise demand_pain 2.84→4.34 → 81.4`, `raise differentiation 2.98→4.98 → 81.9`, `raise competition 4.32→4.82 → 75.9`). **Apply** on the first stored **v2: `PIVOT 73.9 → GO (STABLE) 81.4/100`** (`ui_w4_u7_whatif_v2.png`) | **PASS** |
| **U8** | Challenge a claim → Critic | **Challenge** on the `demand_pain` claim went through ideation `/challenge-objections` and verdict `/challenge-apply` (both `200`) and stored **v3**; no objection was accepted, so the score stayed `81.4` (`ui_w4_u8_challenge.png`). As on 2026-12-06, a challenge that lowers a score was not observed live; it is covered by unit tests in `services/verdict` | **PASS** (defend path only) |
| **U9** | History + side-by-side compare | `/history` listed the runs; `Compare Selected` rendered the 6-dimension comparison of the two invoice-chaser runs (`NO-GO 53.2` vs `NO-GO` on the feasibility gate; feasibility `3.98` vs `3.08`, `ui_w4_u9_compare.png`) | **PASS** |
| **U10** | Idea with no market data (`"Mars turtle quantum basket compiler"`) | Returned `INSUFFICIENT EVIDENCE` (`Cannot issue a score yet (U10)`), listing missing evidence-backed dimensions | **PASS** |
| **20h vs 200h** | `Overdue invoice chaser for freelancers` at `20h` solo vs `200h` team | `20h` solo (`20 h/wk × 1 wk × 1`): **`NO-GO`**, feasibility gate failed, no score (`ui_w4_20h_nogo.png`). `200h` team (`20 h/wk × 5 wk × 2`): all four gates pass and the verdict is **`NO-GO (BORDERLINE) 53.2/100`** (`ui_w4_200h_verdict.png`): the scorer rates competition `1.2` and differentiation `0.8` (funded competitors such as Alder). More hours remove the hard-gate failure but do not make this idea a GO; no single what-if change reaches `T_go = 75`, so the card shows no what-if list | **PARTIAL** (the gate flips as expected; the idea itself scores low) |
| **Poisoned KB** | Prompt-injection strings sent to `critic` `/sanitize-check` & `/input-rail` | `injections_blocked_total` `0 → 3.0`, `blocked_count=2`, `/input-rail` returned `allowed=False`. No poisoned page was inserted in the live KB; the unchanged score is covered by the recorded test `tests/behaviour/test_poisoned_page.py` | **PARTIAL** |

## 3. Earlier `w2` Results for U6–U9 (2026-12-06, for comparison)

Under `w2` (`T_go 64`, `T_no 40`, `floor 1.0`, v1 scorer on CPU): U6 `Overdue invoice chaser for freelancers` gave `PIVOT (STABLE) 58.3` (`ui_verdict_card.png`); U7 applying `raise demand_pain 1.78→4.78` gave `GO (STABLE) 67.3` (`ui_whatif_v2.png`), which would be `PIVOT` under `w4`; U8 stored `v3` with no objection accepted (`ui_challenge.png`); U9 compared `69.6` vs `NO-GO` (`ui_history_compare.png`); the 200h team run was `PIVOT 58.3`.


---


# Known Limits & Next Steps

1. **Verdict quality is still low.** The current baseline (run 4, `w4`) has `0/240` scorer failures and `0/12` false GOs, but accuracy is only `0.250`: GO recall `0/11` (10 human GOs come out as PIVOT) and INSUFFICIENT_EVIDENCE recall `0/10`. 40 ideas is a small set, and scores are not exactly reproducible between runs (run 4 measured `0.250` where the tuner predicted `0.325`). Next: more scored training examples per dimension for the scorer (it is cautious and pulls ideas to PIVOT), and a larger labelled set before tuning again.
2. **The scorer is still far behind the larger model.** v2b (deployed) has `MAE 1.179` on CPU / `1.254` on GPU against `0.365` for the hosted model measured on 2026-12-05, and still abstains on 12–15 of 72 test examples.
3. **Hosted LLM is a local 7B model.** Groq was replaced by Ollama `qwen2.5:7b-instruct` on the laptop GPU because the Groq key was invalid. It has no rate limits and costs nothing, but it is weaker than the hosted model it replaces, and the reported "spend" uses the replaced Groq model's price so the budget gates still work (real spend `0`).
4. **Local-only GPU setup.** Ollama and the socket bridge run as user services (`docs/ollama-local.md`) and do not survive a reboot without re-running two commands. **Ollama listens on `0.0.0.0:11434` without authentication**, so anyone on the same LAN can use it; on an untrusted network bind it to `127.0.0.1` (the bridge only needs that). The base manifests (`k8s/base`) still use the CPU llama.cpp sidecar and Groq.
5. **Memory pressure on the laptop.** During evaluation run 2 every pod on the kind node restarted at once (`run2a-v2b-gpu-node-stall.json` kept for the record): swap was full and about 5.5 GB of scratch files sat on a RAM-backed `/tmp`. Freeing them fixed it; this 30 GB laptop running kind (17 pods), a 7B model and image builds has little headroom.
6. **Reddit not collected.** The official Data API code is written and unit-tested, but no Reddit credentials were available, so there are no Reddit cards and the `scout-reddit` CronJob will fail until they are set. The three-source requirement is met by Hacker News, dev.to and Product Hunt.
7. **KB artefacts not refreshed.** After the 2026-12-07 ingestion (`6,605` cards) the niche clustering, the drift report and `data/snapshots/kb.sql.gz` still describe the earlier `3,835`/`3,994`-card KB. Re-run `analyst-cluster`, `drift` and the snapshot before quoting niche numbers.
8. **Still needs people:** `qB01`–`qB10` need live relevance judgements; the readings of the brief in ADR-005 need the instructor's confirmation; the contribution table needs the team's signatures. Acceptance rows still PARTIAL: `20h` vs `200h` (the gate flips, but the test idea is a NO-GO either way), a challenge that lowers a score live, and a poisoned page in the live KB.
9. **Release:** merging `dev → main` and tagging `v1.0` is left to the team.


---


# Contribution Table

Commit counts from `git shortlog -sne origin/dev` at `434bfec` (same tree as `main` at `e867b8e`), recounted on 2026-12-07. Pull-request rows are as recorded by the team (the GitHub API could not be queried to re-check them). The 2026-12-07 audit-fix PR was made with an AI assistant from Member A's git identity and is listed in the AI-usage log.

| Area | Member A (`Abdullah`, `i243164@isb.nu.edu.pk`) | Member B (`Muhammad Anas`, `i243088@isb.nu.edu.pk`) |
|------|------------------------------------------------|-----------------------------------------------------|
| **Part** | A (Foundation, Data, Verdict Engine & Platform) | B (Agents, Scoring Model, Experience & Release) |
| **Modules owned** | `libs/contracts`, `libs/common`, M2 (`profile`), M4 (`scouts`), M5 (`tools`), M6 (`kb`), M6i (`ingestion`), M7 (`analyst`), M11 (`verdict`), M13 (`agentops`, `evaluation`), M14 (`k8s/`, NetworkPolicy, GitHub Actions, Jenkinsfile) | M1 (`gateway`, `ui`), M3 (`orchestrator`), M8 (`ideation`), M9 (`validators`), M10/M10t (`scorer`, `finetune`), M12 (`critic`), `kind` full deployment, threshold tuning, release |
| **Shared work** | Rubrics (`demand_pain`, `competition`, `differentiation`); 10 retrieval queries (`qA01`–`qA10`) + gate; 40 labelled ideas (`label_A`); `ADR-001`, `ADR-002`; reviewed `part-b` & release PRs | Rubrics (`feasibility`, `risk`, `learning`); 10 retrieval queries (`qB01`–`qB10`); `label_B` + `label_final` (`κ=0.899`) + `w2` tuning (withdrawn, see ADR-005); 72 fine-tune test labels hand-checked; `ADR-003`, `ADR-004`; reviewed `PR #1` & `PR #2` |
| **Commits (`git shortlog`, incl. merges)** | 140 (`abdullah-netiz` 137 + `Abdullah` 3); 137 without merges | 30 (`Muhammad Anas`); 25 without merges |
| **Pull requests** | Authored `#1`, `#2` (merged); Reviewer on `#3` & `#4` | Authored `#3`, `#4` (`part-b → dev`); Reviewed `#1`, `#2` |
| **Approximate hours** | ______ | ______ |
| **Signature** | ____________________ | ____________________ |


<div class="page-break"></div>


# Appendix: Screenshots


### mainprotection.png

![Protected `main`/`dev` branch rules and required PR checks.](screenshots/mainprotection.png)

*Protected `main`/`dev` branch rules and required PR checks.*


### pr1.png

![Part A pull request (`#1`) merged into `dev` with 17 green checks.](screenshots/pr1.png)

*Part A pull request (`#1`) merged into `dev` with 17 green checks.*


### merge_conflict_pr3.jpg

![Merge-conflict exercise (`PR #3`: `chore/tune-tgo-b` vs `PR #2` on `config/verdict.yaml`) resolved cleanly.](screenshots/merge_conflict_pr3.jpg)

*Merge-conflict exercise (`PR #3`: `chore/tune-tgo-b` vs `PR #2` on `config/verdict.yaml`) resolved cleanly.*


### jenkins_stage_view.png

![Jenkins stage view, job `idea-validator`: build #4 green (Build, Push, Migrate, Deploy, Smoke); #3 failed in Deploy and rolled back; #1–#2 failed in Push (GHCR `denied`).](screenshots/jenkins_stage_view.png)

*Jenkins stage view, job `idea-validator`: build #4 green (Build, Push, Migrate, Deploy, Smoke); #3 failed in Deploy and rolled back; #1–#2 failed in Push (GHCR `denied`).*


### jenkins_green_console.png

![Jenkins build #4 console: `SMOKE PASSED (0 failure(s))`, `Deployed 729f066 to namespace idea-validator`.](screenshots/jenkins_green_console.png)

*Jenkins build #4 console: `SMOKE PASSED (0 failure(s))`, `Deployed 729f066 to namespace idea-validator`.*


### jenkins_failing_stage_view.png

![Jenkins deliberate failing run (`idea-validator-failing-demo` #1): Deploy fails (verdict `CrashLoopBackOff`), later stages skipped.](screenshots/jenkins_failing_stage_view.png)

*Jenkins deliberate failing run (`idea-validator-failing-demo` #1): Deploy fails (verdict `CrashLoopBackOff`), later stages skipped.*


### jenkins_failing_rollback_console.png

![Failing run console: `rollback.sh` undid all 14 deployments, `rollback finished`, `Pipeline failed, nothing promoted`.](screenshots/jenkins_failing_rollback_console.png)

*Failing run console: `rollback.sh` undid all 14 deployments, `rollback finished`, `Pipeline failed, nothing promoted`.*


### green_run.png

![Green GitHub Actions `pr-checks` workflow run (GitHub Actions, not Jenkins).](screenshots/green_run.png)

*Green GitHub Actions `pr-checks` workflow run.*


### failed_run.png

![Failing GitHub Actions run demonstrating CI gate enforcement.](screenshots/failed_run.png)

*Failing GitHub Actions run demonstrating CI gate enforcement.*


### result&card_count.png

![KB ingestion card counts (`3,835` cards) and retrieval evaluation output.](screenshots/result&card_count.png)

*KB ingestion card counts (`3,835` cards) and retrieval evaluation output (10 `qA` queries, 2026-12-04).*


### retrieval_20q.png

![Retrieval evaluation on all 20 hand-written queries (fixture), 2026-12-07; this is the CI gate baseline.](screenshots/retrieval_20q.png)

*Retrieval evaluation on all 20 hand-written queries (fixture), 2026-12-07; this is the CI gate baseline.*


### all_pods_running.png

![Full system running in Kubernetes (`kind` cluster `idea-validator`, all 17 deployments/StatefulSets healthy).](screenshots/all_pods_running.png)

*Full system running in Kubernetes (`kind` cluster `idea-validator`, all 17 deployments/StatefulSets healthy).*


### netpol_test.png

![NetworkPolicy live enforcement test (`verdict -> internet` blocked, `tools -> internet` allowed, `verdict -> tools` allowed).](screenshots/netpol_test.png)

*NetworkPolicy live enforcement test (`verdict -> internet` blocked, `tools -> internet` allowed, `verdict -> tools` allowed).*


### rollout_rollback.png

![Kubernetes rollout failure recovery and `kubectl rollout undo` verification.](screenshots/rollout_rollback.png)

*Kubernetes rollout failure recovery and `kubectl rollout undo` verification.*


### finetune_comparison.png

![Earlier fine-tuning comparison (2026-12-05, `n = 72`; v1 measured as a 4-bit HF adapter, superseded by the table below) and `w1` vs `w2` tuning summary.](screenshots/finetune_comparison.png)

*Earlier fine-tuning comparison (2026-12-05, `n = 72`; v1 measured as a 4-bit HF adapter, superseded by the table below) and `w1` vs `w2` tuning summary.*


### finetune_comparison_v2.png

![Fine-tuning comparison, 2026-12-07: base, v1, v2a, v2b (4-bit HF and deployed llama.cpp GGUF) and the stored hosted run, on the 72 hand-checked examples.](screenshots/finetune_comparison_v2.png)

*Fine-tuning comparison, 2026-12-07: base, v1, v2a, v2b (4-bit HF and deployed llama.cpp GGUF) and the stored hosted run, on the 72 hand-checked examples.*


### confusion_matrices.png

![`w1` vs `w2` 4x4 confusion matrices across 40 labelled ideas: identical, because 222/240 scores in that run were scorer failures (Verdict §6).](screenshots/confusion_matrices.png)

*`w1` vs `w2` 4x4 confusion matrices across 40 labelled ideas: identical, because 222/240 scores in that run were scorer failures (Verdict §6).*


### ui_profile.png

![UI `U1`: Student Profile saved (`Python, React`, `20 h/wk`).](screenshots/ui_profile.png)

*UI `U1`: Student Profile saved (`Python, React`, `20 h/wk`).*


### ui_discover.png

![UI `U2`: Discover Projects completed (`2 ranked ideas`).](screenshots/ui_discover.png)

*UI `U2`: Discover Projects completed (`2 ranked ideas`).*


### ui_approval_dialog.png

![UI `U4`: Soft-cap ApprovalDialog (`$0.020 > $0.010`) pausing run for user confirmation.](screenshots/ui_approval_dialog.png)

*UI `U4`: Soft-cap ApprovalDialog (`$0.020 > $0.010`) pausing run for user confirmation.*


### ui_approval_declined.png

![UI `U4`: Declining budget approval halts cleanly without looping.](screenshots/ui_approval_declined.png)

*UI `U4`: Declining budget approval halts cleanly without looping.*


### ui_clarify.png

![UI `U5`: Clarifying questions (`<=3`) paused mid-run before scoring.](screenshots/ui_clarify.png)

*UI `U5`: Clarifying questions (`<=3`) paused mid-run before scoring.*


### ui_run_live.png

![UI `U3`: Live agent state machine timeline and spend tracker.](screenshots/ui_run_live.png)

*UI `U3`: Live agent state machine timeline and spend tracker.*


### ui_verdict_card.png

![UI `U6`: VerdictCard (`PIVOT (STABLE) 58.3/100`) for the `200h` team profile, with 4 gates and 6 scores.](screenshots/ui_verdict_card.png)

*UI `U6`: VerdictCard (`PIVOT (STABLE) 58.3/100`) for the `200h` team profile, with 4 gates and 6 scores.*


### ui_whatif_v2.png

![UI `U7`: What-If applied, version 2 becomes `GO (STABLE) 67.3/100`.](screenshots/ui_whatif_v2.png)

*UI `U7`: What-If applied, version 2 becomes `GO (STABLE) 67.3/100`.*


### ui_challenge.png

![UI `U8`: version 3 after challenging the competition claim; no objection accepted, score unchanged.](screenshots/ui_challenge.png)

*UI `U8`: version 3 after challenging the competition claim; no objection accepted, score unchanged.*


### ui_history_compare.png

![UI `U9`: History and side-by-side 6-dimension idea comparison.](screenshots/ui_history_compare.png)

*UI `U9`: History and side-by-side 6-dimension idea comparison.*


### ui_insufficient_evidence.png

![UI `U10`: `INSUFFICIENT EVIDENCE` card listing missing evidence-backed dimensions.](screenshots/ui_insufficient_evidence.png)

*UI `U10`: `INSUFFICIENT EVIDENCE` card listing missing evidence-backed dimensions.*


### ui_20h_nogo.png

![Same idea, `20h` solo: feasibility gate returns `NO-GO` (`needs 46 h, has 20 h`).](screenshots/ui_20h_nogo.png)

*Same idea, `20h` solo: feasibility gate returns `NO-GO` (`needs 46 h, has 20 h`).*


### ui_w4_u6_verdict_card.png

![UI `U6` (2026-12-07, `w4`): `PIVOT (BORDERLINE) 73.9/100` for the textbook-marketplace idea, with gates, sensitivity flips and the what-if list.](screenshots/ui_w4_u6_verdict_card.png)

*UI `U6` (2026-12-07, `w4`): `PIVOT (BORDERLINE) 73.9/100` for the textbook-marketplace idea, with gates, sensitivity flips and the what-if list.*


### ui_w4_u7_whatif_v2.png

![UI `U7` (`w4`): Apply `raise demand_pain 2.84→4.34` stored version 2, `GO (STABLE) 81.4/100`.](screenshots/ui_w4_u7_whatif_v2.png)

*UI `U7` (`w4`): Apply `raise demand_pain 2.84→4.34` stored version 2, `GO (STABLE) 81.4/100`.*


### ui_w4_u8_challenge.png

![UI `U8` (`w4`): version 3 after challenging the `demand_pain` claim; no objection accepted, score unchanged.](screenshots/ui_w4_u8_challenge.png)

*UI `U8` (`w4`): version 3 after challenging the `demand_pain` claim; no objection accepted, score unchanged.*


### ui_w4_u9_compare.png

![UI `U9` (`w4`): side-by-side comparison of the two invoice-chaser runs.](screenshots/ui_w4_u9_compare.png)

*UI `U9` (`w4`): side-by-side comparison of the two invoice-chaser runs.*


### ui_w4_20h_nogo.png

![`w4`: invoice chaser at `20h` solo, feasibility gate fails, `NO-GO` without a score.](screenshots/ui_w4_20h_nogo.png)

*`w4`: invoice chaser at `20h` solo, feasibility gate fails, `NO-GO` without a score.*


### ui_w4_200h_verdict.png

![`w4`: same idea at `200h` (`20 h/wk × 5 wk × 2`), all gates pass, `NO-GO (BORDERLINE) 53.2/100`.](screenshots/ui_w4_200h_verdict.png)

*`w4`: same idea at `200h` (`20 h/wk × 5 wk × 2`), all gates pass, `NO-GO (BORDERLINE) 53.2/100`.*


### agentops_dashboard.png

![AgenticOps `/dashboard`: 85 runs, 3,240 steps, cost/latency charts.](screenshots/agentops_dashboard.png)

*AgenticOps `/dashboard`: 85 runs, 3,240 steps, cost/latency charts.*


### agentops_drift.png

![AgenticOps `/drift/latest`: `3,994` cards, `100%` 30-day freshness, per-niche counts.](screenshots/agentops_drift.png)

*AgenticOps `/drift/latest`: `3,994` cards, `100%` 30-day freshness, per-niche counts.*


### agentops_trace.png

![AgenticOps `/runs/run_704a90ea11/trace`: structured per-step trace with tokens, cost, and latency.](screenshots/agentops_trace.png)

*AgenticOps `/runs/run_704a90ea11/trace`: structured per-step trace with tokens, cost, and latency.*
