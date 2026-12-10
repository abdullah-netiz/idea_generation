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

## Modules

| Module | Code | Owner | Role |
|---|---|---|---|
| Contracts & common | `libs/contracts`, `libs/common` | A | Pydantic schemas (JSON-schema export); service client, tracer, budget, LLM client, cache keys, replay |
| M1 Gateway & UI | `services/gateway`, `services/ui` | B | JWT auth, rate limits, input rail, SSE pass-through; React UI (profile, discover, run timeline, verdict card, compare) |
| M2 Profile | `services/profile` | A | Versioned profiles, ideas, runs, verdicts (Postgres, Alembic) |
| M3 Orchestrator | `services/orchestrator` | B | Async state machines for Validate and Discover, budget pause/approve, challenge and what-if |
| M4 Scouts | `services/scouts` | A | One CronJob per source; every request through M5 |
| M5 Tool layer | `services/tools` | A | Only internet egress: allow-list, `robots.txt`, rate limits, page budget, cache, injection sanitiser, LLM calls |
| M6 / M6i KB | `services/kb`, `jobs/ingestion` | A | Normalise, dedupe, chunk, embed; hybrid search (pgvector + tsvector, RRF, cross-encoder rerank) |
| M7 Analyst | `services/analyst` | A | Clustering into niches, c-TF-IDF names, trend slopes, gaps, `POST /features` |
| M8 Ideation | `services/ideation` | B | Ideator / Skeptic debate, clone filter, challenge objections |
| M9 / M10 / M10t | `services/validators`, `services/scorer`, `jobs/finetune` | B | Six parallel rubric scorers; fine-tuned GGUF scorer with hosted fallback; QLoRA pipeline |
| M11 Verdict | `services/verdict` | A | Deterministic gates, weighted score, confidence, sensitivity, what-if |
| M12 Critic | `services/critic` | B | Claim checks against KB evidence, input and output rails |
| M13 AgenticOps | `services/agentops`, `jobs/evaluation` | A | Traces, cost, registry, drift, dashboard, evaluation harness |
| M14 Platform | `k8s/`, `Jenkinsfile`, `.github/workflows/` | A | Dockerfiles, Kustomize, NetworkPolicies, CI/CD |
