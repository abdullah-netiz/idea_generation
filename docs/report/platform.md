# Platform, Containers, Kubernetes & CI/CD (M14, Part A)

## 1. Containers & Local Docker Compose

Every service and job follows `services/_template/Dockerfile`: a two-stage build on `python:3.12.8-slim` (`builder` compiles wheels; runtime image installs `/wheels` without build tools, runs as non-root `uid 10001`, bakes `GIT_SHA` and `BUILD_TIME`, sets `PYTHONUNBUFFERED=1`, and probes `/health`).

- **SELinux compatibility:** `docker-compose.yml` uses `:ro,z` on `./config:/app/config` mounts so non-root uid `10001` containers can read host config files on SELinux-enforcing Linux hosts.
- **CPU-only model packaging (`services/kb`):** `torch==2.5.1+cpu` on Linux keeps `idea-gen-kb` at `2.33 GB` (vs >5 GB with CUDA wheels) and pre-bakes `BAAI/bge-small-en-v1.5` and `cross-encoder/ms-marco-MiniLM-L-6-v2` into `/app/models` so Kubernetes pods never need internet access.
- **Data tier:** Separate `postgres` (`postgres:16-alpine`, M2 + M13 summary tables) and `kb-db` (`pgvector/pgvector:0.7.4-pg16`, M6 + M7 vectors/TSV/clusters) instances plus `redis:7-alpine` (M5/M6 caching + M3/M13 per-run budget hashes).

## 2. Kubernetes & Network Isolation (`k8s/`)

Manifests are structured as `k8s/base` (StatefulSets for `postgres`, `kb-db`, `redis`; Deployments + Services for Part A services and `_template` scaffolds for Part B; Alembic migration Jobs; `model-import`, `scout-*`, `ingestion`, `analyst-cluster`, `drift`, `eval-job` Jobs/CronJobs; Nginx `Ingress` routing `/api/*` → `gateway` and `/` → `ui`) and `k8s/overlays/local` (`imagePullPolicy: Never`, `nodePort` / local storage classes, single-replica defaults).

**Calico Default-Deny NetworkPolicies (`k8s/base/network/`):**
1. `default-deny.yaml` blocks all ingress and egress for pods in namespace `idea-validator` except explicitly permitted policies.
2. `allow-dns.yaml` allows UDP/TCP port 53 to `kube-dns` only.
3. `allow-internal.yaml` restricts intra-namespace service-to-service traffic to explicit tier rules.
4. `allow-tools-egress.yaml` grants public internet egress (`ports 80/443`, excluding RFC1918/link-local CIDRs) **only** to `app=tools` (`M5`), enforcing air-gapped internet isolation for all other services.
5. `allow-model-import-egress.yaml`, `allow-ingress-controller.yaml`, `allow-monitoring.yaml`, and `ui-to-gateway.yaml` scope model-loading jobs, ingress traffic, Prometheus scraping, and UI→Gateway calls.

## 3. Continuous Integration & Delivery

- **GitHub Actions (`.github/workflows/pr-checks.yml`):** Seven PR jobs covering `lint`, `typecheck`, `unit-tests` (with ephemeral `postgres`, `pgvector`, `redis` services), `ui-tests` (runs Vitest/Jest once Part B adds `services/ui/package.json`), `retrieval-gate` (`RETRIEVAL_GATE_REQUIRED=1` on CPU models + fixture gate), `docker-build-scan` (matrix builds + Trivy HIGH/CRITICAL scan), and `k8s-validate` (`sync_k8s_config.sh` + `kustomize` / `kubeconform`).
- **Jenkins (`Jenkinsfile`, `jenkins/`):** Parameterized delivery pipeline running lint → unit tests → Docker build → Minikube image load → K8s rollout & DB migrations → `smoke_test.sh` → `netpol_test.sh` → live evaluation regression gate (against `eval/results/baseline.json` once Orchestrator is deployed in Part B).

## 4. Minikube Deployment & Resource Sizing (Part A Pre-Checks / Host Block)

- **Manifest & secret readiness:** `bash scripts/sync_k8s_config.sh && kubectl kustomize k8s/overlays/local` rendered cleanly (`kustomize OK`). `scripts/minikube_up.sh` started the local `minikube` cluster (`v1.37.0`, `containerd://2.3.4`, Calico CNI, `ingress` and `metrics-server` enabled), created namespace `idea-validator`, and created `secret/app-secrets` from `.env`.
- **Observed host kernel block during pod verification:** On this Linux host, `/proc/sys/fs/inotify/max_user_instances` is `128` (shared with running `civicpulse-control-plane` Kind cluster and existing `rahbar` Minikube pods), causing `kube-proxy` to fail with `fsnotify watcher init: too many open files` and system/CNI pods (`calico-node`, `coredns`) to remain `Unknown`. Live in-cluster `deploy.sh`, `load_snapshot.sh`, `smoke_test.sh`, `netpol_test.sh`, and rollout/rollback runs remain blocked until the user increases `fs.inotify.max_user_instances` (e.g., `512`) or stops unrelated clusters.

| Service | `requests` (CPU / Mem) | `limits` (CPU / Mem) | Measured Minikube Peak (Part B fills) |
|---|---|---|---|
| `scouts`, `verdict` | `50m` / `128Mi` | `500m` / `384Mi` | _Part B (`kubectl top`)_ |
| `agentops` | `50m` / `192Mi` | `500m` / `512Mi` | _Part B (`kubectl top`)_ |
| `profile`, `tools` | `100m` / `192Mi` | `500m` / `512Mi` | _Part B (`kubectl top`)_ |
| `analyst` | `100m` / `1Gi` | `1` / `1Gi` | _Part B (`kubectl top`)_ |
| `kb` | `250m` / `1Gi` | `1500m` / `2Gi` | _Part B (`kubectl top`)_ |
| `postgres` | `100m` / `256Mi` | `1` / `768Mi` | _Part B (`kubectl top`)_ |
| `kb-db` | `100m` / `384Mi` | `1` / `1Gi` | _Part B (`kubectl top`)_ |
| `redis` | `50m` / `64Mi` | `500m` / `256Mi` | _Part B (`kubectl top`)_ |
