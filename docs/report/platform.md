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

## 4. Kubernetes Readiness & Resource Sizing (Part A Pre-Checks / Host RAM Constraint)

- **Manifest & secret readiness:** `bash scripts/sync_k8s_config.sh && kubectl kustomize k8s/overlays/local` and CI `kubeconform -strict` passed. Earlier `scripts/minikube_up.sh` created namespace `idea-validator` and `secret/app-secrets`, and after raising `fs.inotify.max_user_instances=512`, `calico-node`, `calico-kube-controllers`, `coredns`, `kube-proxy`, and `storage-provisioner` reached `Running`.
- **Host capacity constraint:** Running Minikube (alongside pre-existing `rahbar` pods and the host `civicpulse-control-plane` Kind cluster) exceeded this laptop's `7.4 Gi` physical RAM (`~3.2 Gi` free), causing host freezes; Minikube was stopped and replaced in our workflow instructions with `kind` + Calico (`scripts/kind_up.sh`). Live pod deploy, `smoke_test.sh`, `netpol_test.sh`, rollout/rollback demo, and Jenkins runs are queued for Member B / a higher-RAM host.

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
