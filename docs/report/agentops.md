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

## 5. Part A Verification & Live Results (Part B Adds Orchestrator/Eval)

- **Compose end-to-end smoke (`smoke-compose-1`):** `M4` `POST /scout` (`hn`, `limit=5`) and `M5` `POST /fetch` (cache miss `from_cache: False` → hit `from_cache: True`, unlisted domain blocked `403 domain_not_allowed`) propagated trace spans asynchronously to `agentops`. `GET /runs/smoke-compose-1/trace` returned a `6`-record nested call tree, `GET /runs/smoke-compose-1/cost` aggregated zero-token tool/scout spans (`scout_hn`: `2` steps, `tools`: `4` steps), `GET /registry` listed all `6` Part A prompt/rubric files with SHA-256 hashes, `POST /drift/compute` + `GET /drift/latest` computed live freshness (`share_fetched_30d: 1.0` across `3,835` cards), and `GET /dashboard` + `GET /dashboard/data` returned `200`.
- **Unit & offline harnesses:** `agentops` (`37` tests), `jobs/evaluation` (`13` tests), and `tests/behaviour` (`14` recorded-replay tests) pass against local unit and Compose service dependencies.

_Part B populates live orchestrator-to-evaluation run metrics (`eval-<sha>.json`), populated dashboard screenshot with LLM spend/latency/fallback counters, and full replay diffs._
