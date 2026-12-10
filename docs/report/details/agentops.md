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
