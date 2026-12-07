# idea_generation — Idea Generator with Go / No-Go

CS4032 Software Construction and Development — semester project.

An interactive multi-agent system that helps a student choose a project:

- **Discover**: give a profile (skills, hours, team size, compute, goal) and get ranked project ideas built from gaps found in public data (Hacker News, dev.to, GitHub, YC directory, Product Hunt; Reddit once its API credentials are set).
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

> **Local overlay note.** `k8s/overlays/local` points the hosted LLM and the scorer model at **Ollama on the host GPU** (`qwen2.5:7b-instruct` and `scorer-lora:v2`) through a bridge container at `172.18.0.100:11434`. That needs the one-time setup in [`docs/ollama-local.md`](docs/ollama-local.md). Without it, remove `hosted-llm-ollama.yaml`, `scorer-gpu-ollama.yaml` and the two `allow-*-ollama.yaml` entries from `k8s/overlays/local/kustomization.yaml` to use Groq and the CPU llama.cpp sidecar from `k8s/base`.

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

## 4. Start the Full System (Kubernetes: `kind` + Calico or `minikube`)

```bash
# Option A: kind with Calico CNI (16 GB RAM laptops)
bash scripts/kind_up.sh
# Option B: minikube with Calico CNI
# bash scripts/minikube_up.sh

# Create Kubernetes secrets from .env (only tools reads upstream API keys)
kubectl -n idea-validator create secret generic app-secrets \
  --from-env-file=<(grep -E '^(POSTGRES_PASSWORD|KB_DB_PASSWORD|JWT_SECRET|HOSTED_LLM_API_KEY|GITHUB_TOKEN|PRODUCTHUNT_TOKEN|REDDIT_CLIENT_ID|REDDIT_CLIENT_SECRET)=' .env)

TAG=$(git rev-parse --short=7 HEAD)
bash scripts/build_images.sh "$TAG"
bash scripts/kind_load.sh "$TAG"        # or push to GHCR / eval $(minikube docker-env)
bash scripts/sync_k8s_config.sh
bash scripts/apply_k8s.sh "$TAG"
bash scripts/run_migrations.sh "$TAG"

# Load prebuilt KB snapshot (3,835+ cards) and compute initial clusters/gaps
FORCE=1 bash scripts/load_snapshot.sh https://github.com/abdullah-netiz/idea_generation/releases/download/kb-snapshot-v1/kb.sql.gz
kubectl -n idea-validator create job --from=cronjob/analyst-cluster analyst-cluster-init
kubectl -n idea-validator wait --for=condition=complete job/analyst-cluster-init --timeout=600s

# Import fine-tuned Q4_K_M GGUF model into the models PVC & deploy all 14 services
kubectl -n idea-validator apply -f k8s/base/jobs/model-import-job.yaml
kubectl -n idea-validator wait --for=condition=complete job/model-import --timeout=600s
bash scripts/deploy.sh "$TAG"

kubectl -n idea-validator get pods
bash scripts/smoke_test.sh
bash scripts/netpol_test.sh            # non-M5 pod cannot reach internet, M5 can
```

- **Web UI:** `http://localhost:8080/` (via `kind` Ingress) or `http://$(minikube ip)/`
- **AgenticOps Dashboard:** `kubectl port-forward -n idea-validator svc/agentops 8090:8000` → `http://localhost:8090/dashboard`
- **Rollback:** `bash scripts/rollback.sh` (or `kubectl -n idea-validator rollout undo deploy/<name>`)

## 5. UI Walkthrough (`U1`–`U10`)

1. **Account & Profile (`/profile`, `U1`):** Sign up / sign in, enter skills, weekly hours, weeks available, team size, compute tier, goal, and interests; saving bumps `profile_version` and invalidates stale cached verdicts.
2. **Discover Projects (`/discover`, `U2`–`U4`):** Enter a niche hint (e.g. `devtools`), watch the live agent timeline (`niches → debate → validate_each → rank`) and spend counter (`U3`); if estimated cost exceeds `max_cost_usd` (`ApprovalDialog`, `U4`), approve to continue or decline to finish with partial results. View ranked survivors alongside dropped ideas + reasons.
3. **Validate Idea (`/` → `VerdictCard`, `U5`–`U8`, `U10`):** Submit a title + description. Brief/ambiguous ideas whose unknown fields flip M11's min/max check pause for `≤3` clarifying questions (`U5`), then produce either a full `VerdictCard` (`U6`: verdict badge, `STABLE`/`BORDERLINE` sensitivity, 4 ordered gates, 6 dimension score bars with KB evidence citations, weights, and confidence) or `INSUFFICIENT EVIDENCE` (`U10`) explaining what is missing without inventing a score.
4. **What-If & Critic Challenge (`U7`–`U8`):** Click **"What would make this GO?" → Apply** (`U7`) to compute `v2` in M11 and compare deltas vs `v1`; click **Challenge** on any claim (`U8`) to invoke the Skeptic + Critic against M6 evidence.
5. **History & Compare (`/history`, `U9`):** Browse all past ideas/versions and select any two to inspect a side-by-side 6-dimension comparison.

## 6. CI/CD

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

The report PDF is generated: edit the section files in `docs/report/*.md` (not `report.md`), then

```bash
pip install markdown==3.7 && npm install --prefix /tmp/mermaid mermaid@11
python scripts/build_report.py --mermaid-js /tmp/mermaid/node_modules/mermaid/dist/mermaid.min.js
```
