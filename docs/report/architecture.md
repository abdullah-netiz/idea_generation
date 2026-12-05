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
