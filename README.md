# idea_generation — Idea Generator with Go / No-Go

CS4032 Software Construction and Development — semester project.

An interactive multi-agent system that helps a student choose a project:

- **Discover**: give a profile (skills, hours, team size, compute, goal) and get ranked project ideas built from gaps found in public data (Hacker News, GitHub, YC directory, Product Hunt, Reddit).
- **Validate**: bring an idea and get **GO / PIVOT / NO-GO / INSUFFICIENT EVIDENCE**, with evidence links, six dimension scores, confidence, stability and "what would make this GO".

Language models only produce evidence-backed scores. A deterministic, unit-tested Verdict Engine (M11) decides the verdict.

## Modules

| Module | Folder | Status |
|--------|--------|--------|
| Shared schemas / helpers | `libs/contracts`, `libs/common` | done |
| M2 Profile, Session & Cache | `services/profile` | done |
| M4 Scouts | `services/scouts` | done |
| M5 Tool Layer (only internet exit) | `services/tools` | done |
| M6 Knowledge Base (hybrid search + rerank) | `services/kb` | done |
| M6i Ingestion | `jobs/ingestion` | done |
| M7 Niche & Trend Analyst | `services/analyst` | done |
| M11 Verdict Engine | `services/verdict` | done |
| M13 AgenticOps + evaluation | `services/agentops`, `jobs/evaluation` | done |
| Platform | `docker-compose.yml`, `k8s/`, `.github/workflows/`, `Jenkinsfile`, `scripts/` | done |
| M1 Gateway + UI, M3 Orchestrator, M8, M9, M10, M12 | `services/{gateway,ui,orchestrator,ideation,validators,scorer,critic}` | done |

## Requirements

Python 3.12, Docker (with Compose v2), kubectl ≥ 1.29, minikube ≥ 1.33 (or `kind` v0.33+ with Calico), Git Bash or Linux/WSL (scripts are bash 4+).

## 1. First-time setup

```bash
git clone https://github.com/abdullah-netiz/idea_generation.git && cd idea_generation
git switch main                        # or dev for active integration
make chmod                             # mark scripts executable (also records +x in git)
cp .env.example .env                   # fill POSTGRES_PASSWORD, KB_DB_PASSWORD, JWT_SECRET,
                                       # HOSTED_LLM_API_KEY, GITHUB_TOKEN (others optional)
python -m venv .venv && source .venv/bin/activate      # Windows Git Bash: .venv/Scripts/activate
pip install -r requirements-dev.txt -e libs/contracts -e libs/common
```

## 2. Run the tests

Each service/job has its own `pytest.ini` (they all use a package named `src`), so run them per folder:

```bash
bash scripts/test_all.sh               # installs nothing; runs pytest in every folder with a pytest.ini
# or one at a time, e.g.
cd services/verdict && pip install -r requirements.txt && pytest -q
```

Database tests run only when `TEST_DATABASE_URL` / `TEST_KB_DATABASE_URL` are set; the retrieval gate (`eval/retrieval`) downloads the embedding and reranker models on first run.

## 3. Run locally with Docker Compose (development)

```bash
docker compose up -d postgres kb-db redis
docker compose run --rm migrate-app && docker compose run --rm migrate-kb
docker compose up -d --build tools profile kb analyst verdict agentops scouts
docker compose exec scouts python -m src.cli run --source all      # fetch data through M5
docker compose --profile jobs run --rm ingestion                   # build idea cards + embeddings
docker compose exec analyst python -m src.cluster                  # niches, trends, gaps
curl -s localhost:8106/stats/coverage                              # card counts per source
```

Host ports: profile 8102, scouts 8104, tools 8105, kb 8106, analyst 8107, verdict 8111, agentops 8113 (dashboard: <http://localhost:8113/dashboard>).

## 4. Run on Kubernetes (minikube + Calico)

```bash
bash scripts/minikube_up.sh            # minikube --cni=calico, ingress, metrics-server, namespace
# create the secret it prints (values from .env), then:
TAG=$(git rev-parse --short HEAD)
eval $(minikube docker-env)            # build straight into minikube (or push to ghcr: scripts/push_images.sh)
bash scripts/build_images.sh $TAG
bash scripts/apply_k8s.sh $TAG
bash scripts/run_migrations.sh $TAG
bash scripts/deploy.sh $TAG
kubectl -n idea-validator get pods
bash scripts/smoke_test.sh
bash scripts/netpol_test.sh            # non-M5 pod cannot reach the internet, M5 can
```

Rollback: `bash scripts/rollback.sh` (or `kubectl -n idea-validator rollout undo deploy/<name>`).

## 5. CI/CD

- **GitHub Actions** (`.github/workflows/pr-checks.yml`), on every pull request: `lint`, `typecheck`, `unit-tests`, `ui-tests`, `retrieval-gate`, `docker-build-scan`, `k8s-validate`.
- **Jenkins** (`Jenkinsfile`, setup in `jenkins/README.md`): build → push → migrate → deploy → smoke test, plus a nightly evaluation. A failure triggers a rollback.

## Repository layout

```
libs/        shared schemas (contracts) and helpers (common)
services/    one folder per deployable module (each has its own Dockerfile)
jobs/        ingestion, evaluation (and finetune, Part B)
config/      verdict rules, budgets, tool allow-list, model/LLM settings (ConfigMaps)
rubrics/     versioned scoring rubrics        prompts/  versioned prompts (Part B)
eval/        labelled verdict set, retrieval queries and gate
k8s/         Kustomize base + overlays, NetworkPolicies, jobs, monitoring values
scripts/     build, deploy, rollback, smoke, netpol, load, snapshot, test helpers
docs/        decision records, AI-usage log, report
```
