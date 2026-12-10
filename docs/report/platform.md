# Platform: Containers, Kubernetes and CI/CD (M14)

## 1. Containers and Kubernetes

Every service and job uses a two-stage Dockerfile on `python:3.12.8-slim` (wheels built in the first stage; runtime runs as non-root uid `10001`, has no build tools, bakes `GIT_SHA`, probes `/health`, runs `apt-get upgrade` to clear Debian CRITICAL CVEs). `kb` uses CPU-only `torch 2.6.0` and bakes its two models into the image, so no pod needs the internet except M5. Data tier: `postgres` (M2, M13), `kb-db` (pgvector, M6/M7), `redis` (caches, budgets).

`k8s/base` holds StatefulSets for the three stores, Deployments and Services for the 14 services, migration Jobs, a model-import Job, CronJobs (`scout-*`, `ingestion`, `analyst-cluster`, `drift`) and an Ingress (`/api/*` → gateway, `/` → UI). `k8s/overlays/local` adds the GPU path (§3), a gateway HPA and single replicas. The cluster is `kind` with Calico (default CNI disabled) and ingress-nginx.

**NetworkPolicies:** default deny for all ingress and egress in the namespace; DNS only to kube-dns; service-to-service traffic only along explicit tier rules; **internet egress (80/443, private ranges excluded) only for `tools` (M5)**; separate narrow rules for model import, ingress, monitoring and the Ollama bridge (only `tools` and `scorer` may reach `172.18.0.100:11434`). `scripts/netpol_test.sh` checks that `verdict → example.com` is blocked while `tools → example.com` and `verdict → tools:8000` work.

## 2. Requests and Limits: How They Were Measured

A load test (`scripts/load.sh`: 20 validate runs through the gateway, 5 at a time, CPU scorer) sampled `kubectl top pods` every 10 s (`323` samples, `eval/results/kubectl_top.csv`): `20/20` runs succeeded, p50 `43.5 s`, p95 `52.1 s`. Requests were set near the observed p50, limits above the observed peak with headroom. Three bottlenecks came out of it: `kb` was OOM-killed under 7 concurrent CPU searches (fixed by a lock around the embedder and reranker, 2 BLAS threads and a `3 Gi` limit); `orchestrator` sat at its `500m` CPU limit (raised to `1000m`); the CPU scorer needed ~35 s on long prompts against a 20 s timeout (shorter prompts, a score cache, `120 s` timeout).

| Service | p50 CPU / mem | Peak CPU / mem | Requests | Limits |
|---|---|---|---|---|
| `scorer` (llama.cpp + wrapper) | 27m / 1292Mi | 3815m / 1293Mi | 300m / 1120Mi | 4500m / 2304Mi |
| `kb` | 5m / 542Mi | 92m / 626Mi | 250m / 1Gi | 1500m / 3Gi |
| `orchestrator` | 461m / 101Mi | 499m / 103Mi | 250m / 128Mi | 1000m / 256Mi |
| `profile` | 127m / 77Mi | 259m / 78Mi | 100m / 192Mi | 500m / 512Mi |
| `gateway` (HPA) | 104m / 61Mi | 170m / 62Mi | 100m / 96Mi | 500m / 256Mi |
| `agentops` | 77m / 103Mi | 192m / 105Mi | 50m / 192Mi | 500m / 512Mi |
| `validators` | 48m / 70Mi | 165m / 71Mi | 50m / 96Mi | 500m / 256Mi |
| other services (each) | ≤ 6m / ≤ 81Mi | ≤ 77m / ≤ 82Mi | 25–100m / 64Mi–1Gi | 200m–1 / 128Mi–1Gi |
| `kb-db`, `postgres`, `redis` | 24–35m / 16–79Mi | 35–65m / 16–81Mi | 50–100m / 64–384Mi | 500m–1 / 256Mi–1Gi |

## 3. Local GPU Path

The Groq key was rejected and Groq's free tier had cost `171/240` scores, so in `k8s/overlays/local` the hosted LLM is **Ollama `qwen2.5:7b-instruct` on the laptop GPU** (OpenAI-compatible, still called through M5), and the scorer GGUF is served by the same Ollama (`SCORER_MAX_INFLIGHT=3`, one process-wide semaphore). Rootless Docker's networks overlap the laptop's own addresses, so pods cannot reach the host; a `socat` user service exposes Ollama on a Unix socket and a small container at `172.18.0.100` on the kind network forwards to it (`docs/ollama-local.md`). Per-score p50 fell from `4.7 s` to `463 ms`.

## 4. CI/CD

**GitHub Actions** (`pr-checks.yml`): protected `main` and `dev` need one review and seven checks: lint, typecheck, unit tests, UI tests, retrieval gate, Docker build + Trivy scan (fails on a fixable CRITICAL) and kustomize + kubeconform. Run `47497423535` passed all 17 jobs; run `47493311920` is the failing run before the CVE fix.

**Jenkins** (`Jenkinsfile`): SCM poll every 2 minutes and a nightly timer. Checkout → Unit tests (all 21 suites in a Python container) → Build (tag = commit SHA, 16 images) → Push (GHCR, with retries) → Migrate → Deploy → Smoke → nightly evaluation + `check_eval.sh`. Any failure after Deploy runs `scripts/rollback.sh`.

| Build(s) | Result | What happened |
|---|---|---|
| 1–2 (12-07) | failed in Push | GHCR answered a push with `denied`; fixed by a retry loop |
| 3 (12-07) | failed in Deploy, **rolled back** | 7 deployments lacked `imagePullSecrets` and could not pull (`401`); `rollback.sh` returned all 14 to the previous images |
| 4 (12-07) | green (tests skipped) | build, push, deploy, smoke passed |
| failing demo (12-07) | failed, **rolled back** | a commit that crashes `verdict` at start: CrashLoopBackOff, rollout timed out, all 14 deployments undone |
| 6 (12-10) | failed in Unit tests | 20/21 suites passed; `kb` could not install its dependencies: disk full (`Errno 28`) |
| **7–11 (12-10)** | **green, with tests** | `21/21` suites, 16 images, deploy, smoke `15/15`; 7.6–8.6 min each (build 7: 31.6 min, one image re-downloaded its dependencies) |

**Reboot recovery.** After a laptop restart the cluster did not come back: Ollama's transient units were gone, containerd in the node hung, `kb` stuck in its init container, a stale hostPort rule blackholed `localhost:8080`, and ingress-nginx ran out of inotify instances. `scripts/local_recover.sh` (`make recover`) fixes the first four in order and prints the `sysctl` for the fifth. A second, unplanned reboot during evaluation run 5 tested it: everything answered `200` again after `45 s`.

**Live-cluster bugs fixed** (2026-12-07/10, details in `docs/report/details/platform.md`): overlay resources created in `default`; scorer `502` when the hosted fallback failed after a local abstention; Ollama has no `/health`; Product Hunt answers only `POST`; Jenkins base image too old for its plugins; and on the challenge path (UI §2): the objection mapped to the wrong dimension, the Skeptic echoing the disputed claim, and the Critic judging against a different quote of the same chunk (fixed with `kb /evidence/{id}?q=`).
