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
