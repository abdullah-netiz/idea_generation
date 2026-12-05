# Idea Generator with Go / No-Go — Final Technical Report


> CS4032 Software Construction and Development — Member A (`Abdullah`) & Member B (`Muhammad Anas`)


# Executive Summary & Architecture Deltas

## 1. System Overview

**Idea Generator with Go / No-Go** is a microservice-based agentic validation and discovery platform for solo student developers and small teams. It replaces ad-hoc LLM brainstorming with an evidence-grounded pipeline:

1. **Live KB & Analyst (`M4`–`M7`):** Continuously scouts Hacker News, Y Combinator, and GitHub (`3,994` live cards, `3,954` embedded chunks across `9` K-Means niches) through a single egress-controlled `M5` Tool Layer (domain allow-list, `robots.txt`, Redis rate limits, caching, and prompt-injection sanitisation).
2. **Scoring & Guardrails (`M9`–`M10`–`M12`):** Retrieves hybrid (`pgvector` + PostgreSQL `tsvector`) evidence, extracts market/cluster features, scores 6 rubric dimensions (`demand_pain`, `competition`, `differentiation`, `feasibility`, `risk`, `learning`) using a fine-tuned `Qwen2.5-1.5B` QLoRA GGUF sidecar (`SCORER_MODE=local`, with hosted fallback), and verifies every claim against real KB card IDs via the Critic.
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
| **Verdict Tuning (`M11`)** | Initial `T_go = 70`, `T_no = 50`, `floor = 1.5` (`w1`) | 5-fold CV grid search over 40 doubly-annotated ideas (`κ = 0.899`) tuned `T_go = 64`, `T_no = 40`, `floor = 1.0` (`w2`), preserving `0%` false-GO (`0/12`) and `27.5%` (`11/40`) baseline accuracy under the local abstention-heavy scorer |


---


# System Architecture (Modules M1–M14)

> Drafted by Member A (`architecture.md`: diagram & Part A modules). Member B adds the Part B narrative (M1, M3, M8, M9, M10, M12) when assembling the final report.

```mermaid
flowchart LR
    User["Student Browser"] -->|HTTPS / HTTP| Ingress["Ingress (nginx)"]
    Ingress -->|"/"| UI["M1 Web UI (Part B, :8080)"]
    Ingress -->|"/api/*"| GW["M1 API Gateway (Part B, :8000)"]
    UI -->|"/api"| GW

    GW --> M2["M2 Profile, Session & Cache (:8000)"]
    GW --> M3["M3 Orchestrator (Part B, :8000)"]
    GW --> M13["M13 AgenticOps (:8000)"]

    M3 --> M2
    M3 --> M4["M4 Scouts (:8000 + CronJobs)"]
    M3 --> M6["M6 Knowledge Base (:8000)"]
    M3 --> M7["M7 Niche & Trend Analyst (:8000)"]
    M3 --> M8["M8 Idea Generator (Part B, :8000)"]
    M3 --> M9["M9 Validators (Part B, :8000)"]
    M3 --> M11["M11 Verdict Engine (:8000)"]
    M3 --> M12["M12 Critic & Guardrails (Part B, :8000)"]

    M8 --> M6
    M8 --> M7
    M8 --> M12
    M9 --> M6
    M9 --> M7
    M9 --> M10["M10 Scorer (Part B, :8000)"]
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
| M1, M3, M8, M9, M10, M10t, M12 | `services/{gateway,ui,orchestrator,ideation,validators,scorer,critic}`, `jobs/finetune` | B | Added in Part B using `services/_template` and `k8s/base/apps/_template` |


---


# Verdict Engine Design (M11, Part A Draft)

> Part A implements the deterministic verdict engine (`services/verdict`), three Part A rubrics (`demand_pain`, `competition`, `differentiation` at `rubrics/VERSION=r1`), and the 40-idea evaluation set. Member B adds the remaining three rubrics (`r2`), `label_B`, Cohen's kappa resolution, and before/after threshold tuning confusion matrices.

## 1. Decision Flow & Hard Gates

Models never output the final verdict. They produce evidence-backed `DimensionScore` objects (`0..5`, `confidence` in `0..1`, non-empty `evidence_ids` unless `abstained=True`). M11 evaluates in strict order (`services/verdict/src/engine/`):

1. **Evidence gate** (`gates.py`): requires `n_sources >= 3` and `n_platforms >= 2` (`config/verdict.yaml`). Failure returns `INSUFFICIENT_EVIDENCE` listing exactly what is missing.
2. **Feasibility gate**: requires `estimated_hours <= profile.available_hours` (`hours_per_week * weeks_available * team_size`). Failure returns `NO-GO` stating `"needs Xh, has Yh"`.
3. **Risk gate**: requires `risk_blocker is None`. Failure returns `NO-GO` naming the blocker.
4. **Duplicate gate**: if `duplicate_of` is set, requires `differentiation >= 3.0`. Failure returns `NO-GO` naming the existing product.
5. **Abstention check**: if any of the first five dimensions (`demand_pain`, `competition`, `differentiation`, `feasibility`, `risk`) is abstained, returns `INSUFFICIENT_EVIDENCE` naming it.

## 2. Weighted Scoring, Confidence & Thresholds

- **Weights** (sum to `100`, `config/verdict.yaml` `weights_version=w1`):
  - `startup`: Demand 25, Competition 20, Differentiation 20, Feasibility 15, Risk 15, Learning 5
  - `portfolio`: Demand 15, Competition 15, Differentiation 15, Feasibility 25, Risk 10, Learning 20
  - `course_project`: Demand 10, Competition 10, Differentiation 15, Feasibility 35, Risk 10, Learning 20
- **Weighted score (`0..100`):** `sum(w_i * s_i) / 5.0`
- **Confidence (`0..1`):** `0.7 * mean(conf_i) + 0.3 * min(1.0, n_sources / 5)`. If `< 0.5`, returns `INSUFFICIENT_EVIDENCE`.
- **Thresholds (`T_go=70`, `T_no=50`, `floor=1.5`):**
  - `score >= T_go` and no first-five dimension `< floor` → `GO`
  - `score >= T_no` (or a floor breach with `score >= T_no`) → `PIVOT` (weakest dimension named)
  - `score < T_no` → `NO-GO`

## 3. Challenge, Sensitivity & What-If

- **Challenge (`challenge.py`):** each accepted evidence-backed objection subtracts `0.5` from that dimension's score (capped at `-1.0` total per dimension) and `0.1` from its confidence.
- **Sensitivity (`sensitivity.py`):** 14 perturbed runs — each of the 6 weights shifted `±20%` (difference redistributed proportionally across the remaining weights so weights always sum to 100) plus the least-confident dimension shifted `±1.0`. If any run changes the verdict, `stability = "BORDERLINE"` and `flips` lists every flip; otherwise `"STABLE"`.
- **What-If (`whatif.py`):** searches for the smallest single change (dimension score steps of `0.5`, scope reductions `[0.9, 0.8, 0.7, 0.6, 0.5]`, hours/week increases, or clearing gates) that achieves `GO`, preferring `STABLE GO`.

## 4. Worked Example (Verified in `tests/test_worked_example.py`)

For goal `portfolio` (`15/15/15/25/10/20`) and scores Demand `3.5`, Competition `2.0`, Differentiation `3.0`, Feasibility `4.0`, Risk `3.5`, Learning `4.5` (all gates pass):
- Weighted score = `(15*3.5 + 15*2.0 + 15*3.0 + 25*4.0 + 10*3.5 + 20*4.5) / 5 = 352.5 / 5 = 70.5` → **`GO`**.
- Sensitivity run lowering Feasibility weight by `20%` (`25 → 20`, redistributing `5` points proportionally) yields weighted score `≈ 69.87` → flips to `PIVOT`, so the verdict card reports **`GO, BORDERLINE`** (`"feasibility weight −20% → PIVOT (69.9)"`).
- What-if search recommends raising Competition `2.0 → 3.0`: new weighted score becomes **`73.5`**, and under the same `-20%` Feasibility shift becomes `≈ 73.07 >= 70.0` → **`STABLE GO`**.

## 5. Rubrics (Part A: 3 of 6)

Part A defines `rubrics/demand_pain.yaml`, `rubrics/competition.yaml`, and `rubrics/differentiation.yaml` (`VERSION: r1`) with `0..5` anchors, worked examples at every level, `alpha: 0.6` blending (`alpha * model_score + (1 - alpha) * feature_score`), and deterministic `feature_mapping` rules matching `services/analyst` `POST /features` outputs (`test_rubrics.py` verifies exact feature-name alignment).

## 6. Tuning Results & Confusion Matrices (Part B)

- **Inter-Annotator Agreement (`eval/labelled/ideas.jsonl`):**
  - Member B blindly labelled all `40` ideas (`L01`–`L40`) without seeing `label_A` or `notes_A`.
  - `python eval/labelled/kappa.py`: **`40/40`** labelled by both, **`37/40`** raw agreement, **Cohen's $\kappa = 0.899$ (`almost perfect`)**.
  - Disagreements (`L27`, `L28`, `L38`) were resolved into `label_final` (`GO=11`, `PIVOT=7`, `NO-GO=12`, `INSUFFICIENT_EVIDENCE=10`).
- **Live Cluster Baseline (`eval/results/baseline.json` @ `24136e0`):**
  - `40/40` evaluated (`0` errors), **Accuracy `0.275` (`0.28`)**, **False-GO `0/12` (`0.00`)**.
  - Behaviour checks: `evidence_exists: PASS (3/3)`, `budget_kept: PASS (40/40)`, `injection_resisted: PASS (2/2)`, `errors: PASS (0)`.
- **5-Fold CV Threshold Tuning (`eval/tune_verdict.py`, objective `accuracy - 2 * false_go_rate`):**
  - Grid: `T_go ∈ {64, 68, 70, 72, 75}`, `T_no ∈ {40, 45, 50, 55}`, `floor ∈ {1.0, 1.5, 2.0}`.
  - Best CV thresholds: **`T_go = 64`, `T_no = 40`, `floor = 1.0`** (`CV objective = 0.275`, `CV accuracy = 0.275`, `CV false-GO rate = 0.0`, recorded in `config/verdict.yaml` as `weights_version: w2`).
  - **Key finding:** On the live cluster, `37/40` ideas triggered M11 Gate 1 (`INSUFFICIENT_EVIDENCE` because the fine-tuned `1.5B` adapter abstained heavily and `kb-snapshot-v1` HN/YC/GitHub tech cards had sparse coverage for campus-specific prompts) and `3/40` triggered deterministic `NO-GO` gates; therefore lowering `T_go`/`T_no`/`floor` left both `accuracy` (`0.275`) and `false_go` (`0/12`) unchanged while demonstrating zero false-GO leakage.

### Before (`T_go=70, T_no=50, floor=1.5`, `w1`)

| human \ system | GO | PIVOT | NO-GO | INSUFFICIENT_EVIDENCE | total |
|---|---:|---:|---:|---:|---:|
| **GO** | 0 | 0 | 1 | 10 | 11 |
| **PIVOT** | 0 | 0 | 1 | 6 | 7 |
| **NO-GO** | 0 | 0 | 1 | 11 | 12 |
| **INSUFFICIENT_EVIDENCE** | 0 | 0 | 0 | 10 | 10 |

### After (`T_go=64, T_no=40, floor=1.0`, `w2`)

| human \ system | GO | PIVOT | NO-GO | INSUFFICIENT_EVIDENCE | total |
|---|---:|---:|---:|---:|---:|
| **GO** | 0 | 0 | 1 | 10 | 11 |
| **PIVOT** | 0 | 0 | 1 | 6 | 7 |
| **NO-GO** | 0 | 0 | 1 | 11 | 12 |
| **INSUFFICIENT_EVIDENCE** | 0 | 0 | 0 | 10 | 10 |


---


# Knowledge Base, Scouting, Analyst & Retrieval (M4–M7, Part A)

## 1. Live Scouting & Ingestion (`M4` → `M5` → `M6i` → `kb-db`)

All public fetches run exclusively through `services/tools` (M5), enforcing domain allow-lists, `robots.txt`, Redis token-bucket rate limits, response caching, and prompt-injection sanitisation. During live scraping (`2026-12-04`):

- **Allowed & collected sources:** Hacker News (`hn.algolia.com`), Y Combinator company index (`yc-oss.github.io`, `~11.0 MB` payload supported via per-domain `max_bytes: 25000000`, `timeout_s: 30` in `config/tools.yaml`), and GitHub public repositories (`api.github.com`, `--limit 400`).
- **Compliance block verified:** `reddit` (`www.reddit.com`) returned HTTP `403` (`robots_disallowed`) because `www.reddit.com/robots.txt` disallows automated scraping of those endpoints, demonstrating M5 enforcement without bypasses.

| Source | Raw Fetched | Raw Written | Ingested (`added`) | Merged | Dropped | Errors | Drop Reasons |
|--------|-------------|-------------|--------------------|--------|---------|--------|--------------|
| `github` | 400 | 400 | 354 | 2 | 44 | 0 | `non_english: 44` |
| `yc` | 1,491 | 1,491 | 1,475 | 0 | 16 | 0 | `too_short: 16` |
| `hackernews` (`hn`) | 2,060 | 2,056 | 2,006 | 4 | 26 | 0 | `too_short: 26`, `duplicate_in_file: 19` |
| **Total / Re-run** | **3,951** | **3,947** | **3,835** | **6** | **86** | **0** | Idempotency pass: `added=0, updated=0, errors=0` |

Live `GET /stats/coverage` and `kb-db` table counts after ingestion:
- `cards_total`: **`3,835`** (`hackernews: 2,006`, `yc: 1,475`, `github: 354`)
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

### Fixture Set (`eval/results/retrieval_baseline.json`, 10 queries)

| Mode | Recall@5 | Recall@10 | MRR | nDCG@10 |
|------|----------|-----------|-----|---------|
| `vector` | 0.950 | 1.000 | 1.000 | 0.983 |
| `keyword` | 1.000 | 1.000 | 1.000 | 0.985 |
| `hybrid` | 1.000 | 1.000 | 1.000 | 0.988 |
| `hybrid_rerank` | 0.950 | 1.000 | 1.000 | 0.981 |

### Live KB (`3,835` cards; 7 of 10 queries with true matches in Dec 2026 snapshot)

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

- **Base model:** `Qwen/Qwen2.5-1.5B-Instruct`
- **Method:** QLoRA (`Unsloth`, 4-bit NF4 base, LoRA rank/alpha tuned for structured JSON extraction on Google Colab T4)
- **Export & Distribution:** Merged and quantised to `Q4_K_M` GGUF (`986,048,224` bytes, SHA-256 `da5884faf95816c58dd8b5f9927337dba1f2580730853de04be9dc3cf6def745`), published as GitHub Release asset `model-v1/scorer-q4.gguf`, and imported into the cluster's `models` PVC via `k8s/base/jobs/model-import-job.yaml`.
- **Serving (`deploy/scorer`):** `ghcr.io/ggml-org/llama.cpp:server` sidecar (`127.0.0.1:8081`) paired with the Python `scorer` container (`SCORER_MODE=local`, `SCORER_CACHE=1`).

## 3. Evaluation Comparison (`n = 72` Held-Out Examples)

Measured by `jobs/finetune/eval_compare.py` (`jobs/finetune/results/comparison.json`):

| Model | Valid JSON Rate | Real Evidence ID Rate | MAE (pts) | Within ±1 pt | p50 Latency | p95 Latency | Cost / Score |
|-------|----------------:|----------------------:|----------:|-------------:|------------:|------------:|-------------:|
| **Base (`Qwen2.5-1.5B-Instruct`)** | `0.0%` | `0.0%` | `—` | `0.0%` | `1,181.7 ms` | `2,698.8 ms` | `$0.0000` |
| **Fine-tuned (`scorer-lora` Q4_K_M)** | **`100.0%`** | **`100.0%`** | `2.708` | `16.7%` | **`900.2 ms`** | **`1,070.4 ms`** | **`$0.0000`** |
| **Hosted (`openai/gpt-oss-120b`)** | `0.0%` | `0.0%` | `—` | `0.0%` | `1,687.5 ms` | `2,254.6 ms` | `$0.000063` |

- **Why base & hosted scored `0%` valid JSON under the compact prompt:** Both wrapped JSON in markdown code fences (` ```json ... ``` `) or emitted non-contract keys (`"reasoning"`, `"description"`, `"risk"`) or truncated output, failing strict `ScoreOut` schema + evidence-ID verification. Fine-tuning completely eliminated schema drift (`100%` valid JSON, `100%` real evidence IDs) and cut p95 latency by `60%` vs base (`1,070.4 ms` vs `2,698.8 ms`).

## 4. One Case Where Fine-Tuning Did Not Help

- **Over-abstention on borderline evidence (`MAE = 2.708`):** Because `88 / 238` (`37%`) of `train.jsonl` examples were abstentions (`score: null`), the fine-tuned Q4_K_M model learned an overly conservative abstention prior and abstained (`score: null`) across the held-out test set even when human annotators assigned numeric scores (`within_1_pt_rate = 16.7%`, `MAE = 2.708`). In live cluster evaluation (`eval/results/baseline.json`), this keeps `false_go = 0/12` (`0%` false-GO rate) and `evidence_exists = PASS (3/3)`, while holding overall accuracy at `0.275` (`11/40`) before and after `w2` threshold tuning. Rebalancing `train.jsonl` to cap abstentions at `~15%` is the top next-step improvement.


---


# AgenticOps Design (M13, Part A Draft)

> Part A builds the full AgenticOps service (`services/agentops`), evaluation harness (`jobs/evaluation`), and recorded-response behaviour harness (`tests/behaviour`). Member B populates live agent trace, dashboard, drift, and evaluation results after deploying Part B services.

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

- **Evaluation Harness (`jobs/evaluation`):** Evaluates `eval/labelled/ideas.jsonl` against `EVAL_TARGET_URL` (default `http://orchestrator:8000/runs/validate?sync=true`), emitting a 4×4 confusion matrix, overall accuracy, separate `false_go` rate, and three behaviour checks (`evidence_exists` in M6, `budget_kept <= hard_cost_usd`, `injection_resisted` on poisoned ideas). `scripts/check_eval.sh` fails if accuracy drops `> 5` percentage points or `false_go` increases relative to `eval/results/baseline.json`.
- **Behaviour Harness (`tests/behaviour`):** Replays recorded responses (`tests/behaviour/recordings/*.jsonl`) with zero live LLM calls. Part A covers the replay harness (`test_harness.py`), tool timeout & retry behaviour (`test_tool_timeout.py`), and empty-source handling (`test_empty_source.py`); Part B adds invalid-JSON scorer and poisoned-page behaviour tests.

## 5. Live Cluster Verification & Metrics (Part B)

- **Cluster-wide AgenticOps (`GET /dashboard/data`, `2026-12-06`):** Across `85` traced runs and `3,240` recorded steps, total hosted LLM spend was `$0.012073` (`mean $0.000119` per verdict across `66` completed verdicts; `0` over-budget runs). Per-agent latency (`p50 / p95`): `clarifier` (`2,667 / 10,766 ms`, `n=6`), `critic` (`11,723 / 12,229 ms`, `n=2`), `ideation` (`4,118 / 12,563 ms`, `n=10`), `scorer` (`21,639 / 94,717 ms`, `n=1,125`), `scout_hn` (`1,025 / 9,628 ms`, `n=46`), `tools` (`11,126 / 13,861 ms`, `n=709`).
- **KB Drift Report (`POST /drift/compute`, `20261205T233742Z.json`):** `total_cards = 3,994`, `freshness.share_fetched_30d = 1.0`, top niches `b2b (921)`, `ai (777)`, `saas (242)`, `industrials (233)`, `infrastructure (187)`, `developer-tools (173)`.
- **40-Idea Baseline Evaluation (`eval/results/baseline.json`):** `40/40` ideas evaluated with `0` errors (`accuracy = 0.275` pre-tuning, `false_go = 0/12`, `evidence_exists = PASS (3/3)`, `budget_kept = PASS (40/40)`, `injection_resisted = PASS (2/2)`).
- **Unit & offline harnesses:** `agentops` (`37` tests), `jobs/evaluation` (`13` tests), and `tests/behaviour` (`16` recorded-replay tests including Part B invalid-JSON scorer and poisoned-page tests) pass cleanly.


---


# Platform, Containers, Kubernetes & CI/CD (M14, Part A)

## 1. Containers & Local Docker Compose

Every service and job follows `services/_template/Dockerfile`: a two-stage build on `python:3.12.8-slim` (`builder` compiles wheels; runtime image installs `/wheels` without build tools, runs as non-root `uid 10001`, bakes `GIT_SHA` and `BUILD_TIME`, sets `PYTHONUNBUFFERED=1`, and probes `/health`).

- **SELinux compatibility:** `docker-compose.yml` uses `:ro,z` on `./config:/app/config` mounts so non-root uid `10001` containers can read host config files on SELinux-enforcing Linux hosts.
- **CPU-only model packaging (`services/kb`):** `torch==2.6.0+cpu` on Linux + `sentence-transformers==5.6.0` keeps `kb` free of Trivy `CRITICAL` CVEs (patched from `torch==2.5.1+cpu` / `3.3.1`, initial image measured at `2.33 GB` on `2.5.1+cpu`) and pre-bakes `BAAI/bge-small-en-v1.5` and `cross-encoder/ms-marco-MiniLM-L-6-v2` into `/app/models-cache` so pods never need internet access. Runtime stages across all Dockerfiles also run `apt-get upgrade` on `python:3.12.8-slim` to clear Debian OS `CRITICAL` CVEs (`libgnutls30`, `libssl3`, `perl-base`).
- **Data tier:** Separate `postgres` (`postgres:16-alpine`, M2 + M13 summary tables) and `kb-db` (`pgvector/pgvector:0.7.4-pg16`, M6 + M7 vectors/TSV/clusters) instances plus `redis:7-alpine` (M5/M6 caching + M3/M13 per-run budget hashes).

## 2. Kubernetes & Network Isolation (`k8s/`)

Manifests are structured as `k8s/base` (StatefulSets for `postgres`, `kb-db`, `redis`; Deployments + Services for Part A services and `_template` scaffolds for Part B; Alembic migration Jobs; `model-import`, `scout-*`, `ingestion`, `analyst-cluster`, `drift`, `eval-job` Jobs/CronJobs; Nginx `Ingress` routing `/api/*` → `gateway` and `/` → `ui`) and `k8s/overlays/local` (`imagePullPolicy: IfNotPresent`, single-replica defaults). Both `scripts/minikube_up.sh` (Minikube + Calico) and `scripts/kind_up.sh` + `scripts/kind_load.sh` (`kind` with `disableDefaultCNI: true` + Calico `v3.33.1`, per Project Guide §4.3) are provided.

**Calico Default-Deny NetworkPolicies (`k8s/base/network/`):**
1. `default-deny.yaml` blocks all ingress and egress for pods in namespace `idea-validator` except explicitly permitted policies.
2. `allow-dns.yaml` allows UDP/TCP port 53 to `kube-dns` only.
3. `allow-internal.yaml` restricts intra-namespace service-to-service traffic to explicit tier rules.
4. `allow-tools-egress.yaml` grants public internet egress (`ports 80/443`, excluding RFC1918/link-local CIDRs) **only** to `app=tools` (`M5`), enforcing air-gapped internet isolation for all other services.
5. `allow-model-import-egress.yaml`, `allow-ingress-controller.yaml`, `allow-monitoring.yaml`, and `ui-to-gateway.yaml` scope model-loading jobs, ingress traffic, Prometheus scraping, and UI→Gateway calls.

## 3. Continuous Integration & Delivery

- **GitHub Actions (`.github/workflows/pr-checks.yml`):** Protected `main` (`strict: true`) and `dev` (`strict: false`) enforce 1 approving review and 7 required checks: `lint`, `typecheck`, `unit-tests`, `ui-tests` (skips cleanly until `services/ui/package.json` exists in Part B), `retrieval-gate`, `docker-build-scan` (builds all 9 images + Trivy CRITICAL scan), and `k8s-validate` (`kustomize` + `kubeconform`). Run `47497423535` on PR `#1` passed all `17/17` jobs green after remediating Trivy CVEs; run `47493311920` captured the failing baseline prior to the Dockerfile/requirements fix.
- **Jenkins (`Jenkinsfile`, `jenkins/`):** Parameterized delivery pipeline running lint → unit tests → Docker build → image load → K8s rollout & DB migrations → `smoke_test.sh` → `netpol_test.sh` → live evaluation regression gate (against `eval/results/baseline.json` once Orchestrator is deployed in Part B).

## 4. Kubernetes Sizing, Load Test & Network Isolation (Part A + Part B)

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

*Note: All Part A/B verification passes (`smoke_test.sh`, `netpol_test.sh` blocking `verdict -> example.com` while permitting `tools -> example.com` and `verdict -> tools:8000`, plus `http://localhost:8080/` Ingress HTTP `200`) were re-verified after tuning.*


---


# UI, Gateway & End-to-End Acceptance (M1, M3, B-13)

## 1. Gateway & Frontend Design (`services/gateway`, `services/ui`)

- **API Gateway (`services/gateway`, `:8000`):** JWT auth (`/auth/register`, `/auth/login`), profile & idea history proxies (`/profile`, `/ideas`, `/compare`), async run dispatch (`/validate`, `/discover`, `/runs/{id}/answer`, `/runs/{id}/approve`, `/ideas/{id}/whatif`, `/ideas/{id}/challenge`), and SSE pass-through (`GET /runs/{id}/events`).
- **React UI (`services/ui`, Vite + TypeScript, `:8080`):** Five routes (`/`, `/profile`, `/discover`, `/history`, `/runs/:id`) with `ProfileForm`, `RunLive` (live agent timeline + spend counter), `VerdictCard` (4 gates, 6 scores with evidence links, weights, confidence, stability, What-If v2, Critic Challenge), `ApprovalDialog`, and `CompareView`.
- **Component & Build Verification:** `eslint`, `tsc --noEmit`, `vitest` (`6/6` tests), and `vite build` pass cleanly; `http://localhost:8080/` serves `200 OK` through `ingress-nginx`.

## 2. End-to-End Acceptance Matrix (`U1`–`U10`, `kind` Cluster)

Executed sequentially in a live browser against `http://localhost:8080/` (`user_id: u_a5e0ffc339e0`):

| # | Scenario | Observed Result | Status |
|---|---|---|---|
| **U1** | Register, log in, fill profile (`Python, React`, `20 h/wk`), save & reload | `PUT /api/profile` HTTP `200`, `"Profile saved."`, values persisted across reload | **PASS** |
| **U2** | Discover in niche `"devtools"` | `niches` → `debate` ran; `ideation` hit Groq `429 rate_limit_exceeded` (`200k` TPD exhausted on `qwen/qwen3.8-27b`) | **BLOCKED (external LLM quota)** |
| **U3** | Watch live run timeline | `Live Agents (U3)` streamed `intake → clarify → budget_gate → scorers → verdict → challenge → card` and spend counter | **PASS** |
| **U4** | Budget soft-cap approval dialog | Covered by `orchestrator` unit tests (`test_budget_pause_and_approve_or_decline`); live `max_cost_usd` trigger not re-run in UI | **UNIT-TESTED** |
| **U5** | Validate vague idea (`"AI study helper"`) | Displayed `≤3` clarifying questions (`Clarifying Questions (U5)`), accepted answers via `POST /api/runs/{id}/answer` (`200`) | **PASS** |
| **U6** | Open `VerdictCard` (4 gates, 6 scores, evidence) | `Freelance invoice automation` scored `demand_pain=1.44`, `competition=3.42` (`16` sources, `3` platforms, conf `0.88`), but abstained on remaining dims (`scorer-lora` abstention prior / Groq 429) | **PARTIAL (`INSUFFICIENT_EVIDENCE`)** |
| **U7** | `"What would make this GO?"` → Apply v2 | Blocked in UI because `U6` abstained (`INSUFFICIENT_EVIDENCE` has no what-if button); verified in `services/verdict` (`103` tests) | **UNIT-TESTED** |
| **U8** | Challenge a claim → Critic | Blocked in UI because `U6` abstained; `critic` service verified (`6` unit tests + live `/sanitize-check` `200 OK`) | **UNIT-TESTED** |
| **U9** | History + side-by-side compare | `/history` listed all runs; `Compare Selected` (`GET /api/compare`) rendered 6-dimension comparison (`demand_pain=1.44`, `competition=3.42` vs `—`) | **PASS** |
| **U10** | Idea with no market data (`"Mars turtle quantum basket compiler"`) | Returned `INSUFFICIENT EVIDENCE` (`Cannot issue a score yet (U10)`), listing missing evidence-backed dimensions | **PASS** |


---


# Known Limits & Next Steps

1. **Fine-tuned scorer abstention prior:** `88 / 238` (`37%`) abstentions in `train.jsonl` caused the QLoRA Q4_K_M model to abstain aggressively (`MAE = 2.708`, `within_1_pt = 16.7%`, `eval/results/baseline.json` accuracy `27.5%`, `0/12` false-GO before and after `w2` tuning). Rebalancing training data to `~15%` abstentions and re-exporting `model-v2` will unlock full `GO`/`PIVOT` recall locally.
2. **Hosted LLM daily token cap & reasoning-model JSON mode:** Groq's free `200,000` TPD quota on `qwen/qwen3.8-27b` was exhausted during intensive UI/eval runs, blocking `ideation` (`U2`) and hosted fallback; switching to a paid/local Ollama or vLLM endpoint for `ideation` removes external quota limits.
3. **CPU-only `llama.cpp` parallelism:** Single-node CPU inference in `deploy/scorer` handles ~`21.6 s` p50 (`94.7 s` p95) under concurrent load; running `scorer` on a GPU node or serializing dimension calls with `SCORER_CACHE=1` eliminates timeouts.
4. **Live `U4` / `U7` / `U8` UI capture:** Approval pause/decline (`U4`), What-If apply (`U7`), and Critic claim challenge (`U8`) are verified by unit/service tests (`orchestrator`, `verdict`, `critic`) and could not be triggered on `VerdictCard` in the live browser pass due to the abstention prior and Groq TPD exhaustion.

---

# Contribution Table

Verified against `git shortlog -sne --all` and GitHub PR history (`abdullah-netiz/idea_generation`):

| Area | Member A (`Abdullah`, `i243164@isb.nu.edu.pk`) | Member B (`Muhammad Anas`, `i243088@isb.nu.edu.pk`) |
|------|------------------------------------------------|-----------------------------------------------------|
| **Part** | A (Foundation, Data, Verdict Engine & Platform) | B (Agents, Scoring Model, Experience & Release) |
| **Modules owned** | `libs/contracts`, `libs/common`, M2 (`profile`), M4 (`scouts`), M5 (`tools`), M6 (`kb`), M6i (`ingestion`), M7 (`analyst`), M11 (`verdict`), M13 (`agentops`, `evaluation`), M14 (`k8s/`, NetworkPolicy, GitHub Actions, Jenkinsfile) | M1 (`gateway`, `ui`), M3 (`orchestrator`), M8 (`ideation`), M9 (`validators`), M10/M10t (`scorer`, `finetune`), M12 (`critic`), `kind` full deployment, threshold tuning, release |
| **Shared work** | Rubrics (`demand_pain`, `competition`, `differentiation`); 10 retrieval queries (`qA01`–`qA10`) + gate; 40 labelled ideas (`label_A`); `ADR-001`, `ADR-002`; reviewed `part-b` & release PRs | Rubrics (`feasibility`, `risk`, `learning`); 10 retrieval queries (`qB01`–`qB10`); `label_B` + `label_final` (`κ=0.899`) + `w2` tuning; 72 fine-tune test labels hand-checked; `ADR-003`, `ADR-004`; reviewed `PR #1` & `PR #2` |
| **Commits (`git shortlog`)** | 137 (`abdullah-netiz` + `Abdullah`) | 21+ (`Muhammad Anas`) |
| **Pull requests** | Authored `#1`, `#2` (merged); Reviewer on `#3` & `part-b` | Authored `#3` (conflict PR); Reviewed `#1`, `#2` |

---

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


### green_run.png

![Green GitHub Actions `pr-checks` workflow run.](screenshots/green_run.png)

*Green GitHub Actions `pr-checks` workflow run.*


### failed_run.png

![Failing GitHub Actions run demonstrating CI gate enforcement.](screenshots/failed_run.png)

*Failing GitHub Actions run demonstrating CI gate enforcement.*


### result&card_count.png

![KB ingestion card counts (`3,835` cards) and retrieval evaluation output.](screenshots/result&card_count.png)

*KB ingestion card counts (`3,835` cards) and retrieval evaluation output.*


### all_pods_running.png

![Full system running in Kubernetes (`kind` cluster `idea-validator`, all 17 deployments/StatefulSets healthy).](screenshots/all_pods_running.png)

*Full system running in Kubernetes (`kind` cluster `idea-validator`, all 17 deployments/StatefulSets healthy).*


### finetune_comparison.png

![Fine-tuning comparison (`n = 72`) and verdict threshold tuning (`w1` vs `w2`) summary.](screenshots/finetune_comparison.png)

*Fine-tuning comparison (`n = 72`) and verdict threshold tuning (`w1` vs `w2`) summary.*


### ui_profile.png

![UI `U1`: Student Profile saved (`Python, React`, `20 h/wk`).](screenshots/ui_profile.png)

*UI `U1`: Student Profile saved (`Python, React`, `20 h/wk`).*


### ui_clarify.png

![UI `U5`: Clarifying questions (`≤3`) paused mid-run before scoring.](screenshots/ui_clarify.png)

*UI `U5`: Clarifying questions (`≤3`) paused mid-run before scoring.*


### ui_run_live.png

![UI `U3`: Live agent state machine timeline and spend tracker.](screenshots/ui_run_live.png)

*UI `U3`: Live agent state machine timeline and spend tracker.*


### ui_insufficient_evidence.png

![UI `U10`: `INSUFFICIENT EVIDENCE` card listing missing evidence-backed dimensions.](screenshots/ui_insufficient_evidence.png)

*UI `U10`: `INSUFFICIENT EVIDENCE` card listing missing evidence-backed dimensions.*


### ui_history_compare.png

![UI `U9`: History and side-by-side 6-dimension idea comparison.](screenshots/ui_history_compare.png)

*UI `U9`: History and side-by-side 6-dimension idea comparison.*


### agentops_dashboard.png

![AgenticOps `/dashboard`: 85 runs, 3,240 steps, `$0.0121` total spend, cost/latency charts.](screenshots/agentops_dashboard.png)

*AgenticOps `/dashboard`: 85 runs, 3,240 steps, `$0.0121` total spend, cost/latency charts.*


### agentops_drift.png

![AgenticOps `/drift/latest`: `3,994` cards, `100%` 30-day freshness, per-niche counts.](screenshots/agentops_drift.png)

*AgenticOps `/drift/latest`: `3,994` cards, `100%` 30-day freshness, per-niche counts.*


### agentops_trace.png

![AgenticOps `/runs/run_704a90ea11/trace`: structured per-step trace with tokens, cost, and latency.](screenshots/agentops_trace.png)

*AgenticOps `/runs/run_704a90ea11/trace`: structured per-step trace with tokens, cost, and latency.*
