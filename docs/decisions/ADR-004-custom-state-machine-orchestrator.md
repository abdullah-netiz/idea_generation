# ADR-004: Custom state-machine orchestrator over agent frameworks

| Field | Content |
|-------|---------|
| **Status** | Accepted |
| **Author** | Member B |
| **Date** | 2026-12-06 |
| **Context** | Both workflows (`validate` and `discover`) must pause mid-run for user clarifying answers (`≤3` questions) and budget approvals (`max_cost_usd` soft cap), resume cleanly across HTTP requests, enforce per-step budgets, stream live events over SSE, and support deterministic replay (`REPLAY_RUN`) without pulling in heavy external graph runtimes. |
| **Options** | (1) LangGraph / CrewAI framework, (2) Celery / Temporal workflow engine, (3) custom lightweight async FSM (`services/orchestrator/src/fsm.py`) backed by Redis event streams (`run_events:{run_id}`) and Postgres (`profile` `/runs` persistence). |
| **Decision** | (3) Custom async state machine (`Machine` + `RunContext` in `fsm.py`) with explicit state handlers (`intake → clarify → budget_gate → scorers → verdict → challenge → card` for Validate; `niches → debate → validate_each → rank` for Discover), Redis pub/sub + list history for SSE (`GET /runs/{id}/events`), and `PauseRun` / `StopRun` exceptions for clean human-in-the-loop checkpoints. |
| **Why** | Zero external framework lock-in or version churn; full control over `REPLAY_RUN`, budget enforcement, and partial-result fallback when approval is declined. All `4` orchestrator unit tests (FSM transitions, pause/resume, budget approval/decline, and re-run-only-changed caching) pass deterministically in <1 s, and the container image stays minimal (`python:3.12-slim` + FastAPI/httpx/redis). |
| **Cost** | We maintain ~450 lines of workflow/FSM code (`fsm.py`, `workflows.py`) ourselves instead of reusing pre-built framework adapters. |
| **AI use** | Drafted with an AI assistant; state transitions, pause/resume paths, and test coverage verified by us. |
