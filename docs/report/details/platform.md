# Platform, Containers, Kubernetes & CI/CD (M14)

## 1. Containers & Local Docker Compose

Every service and job follows `services/_template/Dockerfile`: a two-stage build on `python:3.12.8-slim` (`builder` compiles wheels; runtime image installs `/wheels` without build tools, runs as non-root `uid 10001`, bakes `GIT_SHA` and `BUILD_TIME`, sets `PYTHONUNBUFFERED=1`, and probes `/health`).

- **SELinux compatibility:** `docker-compose.yml` uses `:ro,z` on `./config:/app/config` mounts so non-root uid `10001` containers can read host config files on SELinux-enforcing Linux hosts.
- **CPU-only model packaging (`services/kb`):** `torch==2.6.0+cpu` on Linux + `sentence-transformers==5.6.0` keeps `kb` free of Trivy `CRITICAL` CVEs (patched from `torch==2.5.1+cpu` / `3.3.1`, initial image measured at `2.33 GB` on `2.5.1+cpu`) and pre-bakes `BAAI/bge-small-en-v1.5` and `cross-encoder/ms-marco-MiniLM-L-6-v2` into `/app/models-cache` so pods never need internet access. Runtime stages across all Dockerfiles also run `apt-get upgrade` on `python:3.12.8-slim` to clear Debian OS `CRITICAL` CVEs (`libgnutls30`, `libssl3`, `perl-base`).
- **Data tier:** Separate `postgres` (`postgres:16-alpine`, M2 + M13 summary tables) and `kb-db` (`pgvector/pgvector:0.7.4-pg16`, M6 + M7 vectors/TSV/clusters) instances plus `redis:7-alpine` (M5/M6 caching + M3/M13 per-run budget hashes).

## 2. Kubernetes & Network Isolation (`k8s/`)

Manifests are structured as `k8s/base` (StatefulSets for `postgres`, `kb-db`, `redis`; Deployments + Services for all 14 services; Alembic migration Jobs; `model-import`, `scout-*`, `ingestion`, `analyst-cluster`, `drift`, `eval-job` Jobs/CronJobs; Nginx `Ingress` routing `/api/*` → `gateway` and `/` → `ui`) and `k8s/overlays/local` (`imagePullPolicy: IfNotPresent`, single-replica defaults). Both `scripts/minikube_up.sh` (Minikube + Calico) and `scripts/kind_up.sh` + `scripts/kind_load.sh` (`kind` with `disableDefaultCNI: true` + Calico `v3.33.1`, per Project Guide §4.3) are provided.

**Calico Default-Deny NetworkPolicies (`k8s/base/network/`):**
1. `default-deny.yaml` blocks all ingress and egress for pods in namespace `idea-validator` except explicitly permitted policies.
2. `allow-dns.yaml` allows UDP/TCP port 53 to `kube-dns` only.
3. `allow-internal.yaml` restricts intra-namespace service-to-service traffic to explicit tier rules.
4. `allow-tools-egress.yaml` grants public internet egress (`ports 80/443`, excluding RFC1918/link-local CIDRs) **only** to `app=tools` (`M5`), enforcing air-gapped internet isolation for all other services.
5. `allow-model-import-egress.yaml`, `allow-ingress-controller.yaml`, `allow-monitoring.yaml`, and `ui-to-gateway.yaml` scope model-loading jobs, ingress traffic, Prometheus scraping, and UI→Gateway calls.

## 3. Continuous Integration & Delivery

- **GitHub Actions (`.github/workflows/pr-checks.yml`):** Protected `main` (`strict: true`) and `dev` (`strict: false`) enforce 1 approving review and 7 required checks: `lint`, `typecheck`, `unit-tests`, `ui-tests` (`eslint`, `tsc`, `vitest`), `retrieval-gate` (20-query baseline since 2026-12-07), `docker-build-scan` (finds every `services/*/Dockerfile` and `jobs/*/Dockerfile`, currently 16 images, builds each and fails on a fixable Trivy CRITICAL), and `k8s-validate` (`kustomize` + `kubeconform`). Run `47497423535` on PR `#1` passed all `17/17` jobs green after remediating Trivy CVEs; run `47493311920` captured the failing baseline prior to the Dockerfile/requirements fix.
- **Jenkins (`Jenkinsfile`, `jenkins/`):** SCM polling every 2 minutes plus a nightly timer. Stages: Checkout → Unit tests (`scripts/test_all.sh --install` in a `python:3.12` container) → Build (tag = commit SHA) → Push (GHCR) → Migrate (`sync_k8s_config.sh`, `apply_k8s.sh`, `run_migrations.sh`) → Deploy → Smoke (`smoke_test.sh`) → Nightly eval (`run_eval.sh`, then `check_eval.sh` against `eval/results/baseline.json`). A failing stage stops the pipeline, and the `post { failure }` block runs `scripts/rollback.sh` when this build had already deployed.
- **Jenkins runs (2026-12-07).** Jenkins `2.580.3` (`jenkins/Dockerfile`) ran in rootless Docker on this laptop, on the `kind` network, with the two credentials from `jenkins/README.md` (`ghcr-token`, `kubeconfig-minikube`) set up unattended by an init script; secrets were mounted read-only and never written to the repo. All builds used **`SKIP_TESTS=true`**: the unit tests run in GitHub Actions and were run locally before each commit, and on this machine the test stage would have added a long dependency download on a slow network. Pipeline job `idea-validator` on `chore/audit-fixes`:

| Build | Commit | Result | What happened |
|---|---|---|---|
| #1 | `b06b37b` | FAILURE in Push | GHCR answered one image push (`tools`) with `denied`; a manual retry worked. Nothing deployed, so `post` printed "no rollback needed" |
| #2 | `b06b37b` | FAILURE in Push | Same, on `validators`. Fixed by a retry loop in `scripts/push_images.sh` (`8ed310e`) |
| #3 | `8ed310e` | FAILURE in Deploy, **rolled back** | 7 deployments could not pull their new images (`401`, anonymous pull: no `imagePullSecrets`); `rollout status` timed out, and `rollback.sh` returned all 14 deployments to the previous images. Fixed in `729f066` |
| **#4** | **`729f066`** | **SUCCESS** | Build, Push (16 images to GHCR), Migrate, Deploy (14 deployments rolled out), Smoke (`13/13 /ready`, `POST /verdict`, a full validate run through the gateway): **`SMOKE PASSED`** (`jenkins_stage_view.png`, `jenkins_green_console.png`) |

  **Deliberate failing run:** job `idea-validator-failing-demo` built branch `ci/jenkins-failing-demo` (`729f066` plus one commit that raises an error when `services/verdict` starts). Build, Push and Migrate passed; in Deploy the new verdict pod went into `CrashLoopBackOff`, `rollout status` timed out, and `post { failure }` ran `rollback.sh`, which undid all 14 deployments (`rollout undo`) back to `729f066`; `Pipeline failed, nothing promoted` (`jenkins_failing_stage_view.png`, `jenkins_failing_rollback_console.png`). `smoke_test.sh` passed again afterwards. The demo branch was deleted from GitHub after the run and the Jenkins container was stopped, so its SCM polling cannot deploy later pushes.

## 4. Kubernetes Sizing, Load Test & Network Isolation

- **Host environment (`kind` + Calico `v3.33.1` + `metrics-server`):** Full 14-service + 3-DB stack (`17` running pods) deployed cleanly to `kind` cluster `idea-validator` (`614635f`) with Calico NetworkPolicies active and `metrics-server` (`--kubelet-insecure-tls`) providing live `kubectl top pods` and `gateway` HPA metrics.
- **Load test (`N=20`, `C=5` concurrent `POST /validate` runs via `gateway` in `scripts/load.sh`):**
  - `20 / 20` runs succeeded (`0` failed) under `SCORER_MODE=local` (`llama-server` CPU GGUF + Redis deterministic cache) with **`p50 = 43.495 s`**, **`p95 = 52.095 s`**, **`max = 52.095 s`** across `323` `kubectl top pods` samples (`10 s` interval, `eval/results/kubectl_top.csv`).
  - **Bottleneck discovered & fixed during load testing:**
    1. `kb` spiked above `2 Gi` and OOMKilled (`exit 137`) under 7 concurrent PyTorch CPU searches -> fixed by guarding `Embedder.encode` and `Reranker.score` with `self._lock`, serializing `kb_sem = asyncio.Semaphore(1)` in `validators`, setting `OMP_NUM_THREADS=2` / `MKL_NUM_THREADS=2`, and raising `kb` memory limit to `3 Gi`.
    2. `orchestrator` reached `cpu_max = 499m` (`p50 = 461m`) against a `500m` limit -> raised to `requests.cpu = 250m`, `limits.cpu = 1000m`.
    3. `scorer` (`llama-server` CPU) averaged `~35 s` on long uncached prompts vs `20 s` `budgets.yaml` timeout -> trimmed local prompt bloat (`compact=True` -> `ev[:4]`), enabled Redis deterministic score cache (`SCORER_CACHE=1`), and raised `timeouts_s.scorer` to `120 s`.

| Service | `p50` (CPU / Mem) | Peak (CPU / Mem) | Tuned `requests` (CPU / Mem) | Tuned `limits` (CPU / Mem) |
|---|---|---|---|---|
| `scorer` (`llama-server` + wrapper) | `27m` / `1292Mi` | `3815m` / `1293Mi` | `300m` / `1120Mi` | `4500m` / `2304Mi` |
| `kb` | `5m` / `542Mi` | `92m` / `626Mi` *(warm)* | `250m` / `1Gi` | `1500m` / `3Gi` |
| `orchestrator` | `461m` / `101Mi` | `499m` / `103Mi` | `250m` / `128Mi` | `1000m` / `256Mi` |
| `profile` | `127m` / `77Mi` | `259m` / `78Mi` | `100m` / `192Mi` | `500m` / `512Mi` |
| `gateway` (HPA enabled) | `104m` / `61Mi` | `170m` / `62Mi` | `100m` / `96Mi` | `500m` / `256Mi` |
| `agentops` | `77m` / `103Mi` | `192m` / `105Mi` | `50m` / `192Mi` | `500m` / `512Mi` |
| `validators` | `48m` / `70Mi` | `165m` / `71Mi` | `50m` / `96Mi` | `500m` / `256Mi` |
| `tools` | `3m` / `63Mi` | `77m` / `64Mi` | `100m` / `192Mi` | `500m` / `512Mi` |
| `analyst` | `6m` / `81Mi` | `24m` / `82Mi` | `100m` / `1Gi` | `1` / `1Gi` |
| `critic` | `5m` / `48Mi` | `9m` / `48Mi` | `25m` / `64Mi` | `500m` / `256Mi` |
| `ideation` | `3m` / `47Mi` | `5m` / `47Mi` | `25m` / `64Mi` | `500m` / `256Mi` |
| `scouts`, `verdict` | `3–4m` / `47Mi` | `5–7m` / `47Mi` | `50m` / `128Mi` | `500m` / `384Mi` |
| `ui` (`nginx-unprivileged`) | `1m` / `7Mi` | `1m` / `7Mi` | `10m` / `32Mi` | `200m` / `128Mi` |
| `kb-db` | `31m` / `79Mi` | `41m` / `81Mi` | `100m` / `384Mi` | `1` / `1Gi` |
| `postgres` | `35m` / `62Mi` | `65m` / `62Mi` | `100m` / `256Mi` | `1` / `768Mi` |
| `redis` | `24m` / `16Mi` | `35m` / `16Mi` | `50m` / `64Mi` | `500m` / `256Mi` |

*Note: All verification passes (`smoke_test.sh`, `netpol_test.sh` blocking `verdict -> example.com` while permitting `tools -> example.com` and `verdict -> tools:8000`, plus `http://localhost:8080/` Ingress HTTP `200`) were re-verified after tuning.*

## 5. Local GPU Path: Ollama for the Hosted LLM and the Scorer (2026-12-07)

The cluster on this laptop is a **rootless** `kind` cluster (rootless Docker, Calico). Two changes moved the language models onto the laptop GPU (an RTX 4000 Ada, 20 GB). Both live only in `k8s/overlays/local`; `k8s/base` is unchanged (Groq and the CPU llama.cpp sidecar).

- **Hosted LLM = local Ollama `qwen2.5:7b-instruct`, not Groq.** The Groq key was rejected (`401`), and on 2026-12-06 Groq's free-tier limits had cost `171/240` scores. Ollama (standalone build in the home directory, no `sudo`, user service, `0.0.0.0:11434`) exposes an OpenAI-compatible API, so only `HOSTED_LLM_BASE_URL`/`HOSTED_LLM_MODEL` change (`hosted-llm-ollama.yaml`). Calls still go through M5 (`kind=llm`): the endpoint `172.18.0.100` is in the M5 allow-list (`config/tools.yaml`, `llm: true`, `timeout_s 120`), and `allow-tools-ollama.yaml` lets only the tools pod reach that address and port.
- **Scorer v2b on the GPU.** `scorer-gpu-ollama.yaml` points the scorer at the same Ollama (model `scorer-lora:v2`, made from the `model-v2` GGUF) with `LLAMA_MAX_INFLIGHT=3`, and sets **`SCORER_MAX_INFLIGHT=3`** in validators (one process-wide semaphore; before, each request had its own, so the limit was not enforced). `allow-scorer-ollama.yaml` opens only that address to the scorer pod. Per-score p50 latency fell from `4.7 s` (llama.cpp, 4 CPU threads) to `463 ms`; a 40-idea evaluation fell from about 30 to about 5 minutes with `0/240` scorer failures. The CPU fallback (more llama.cpp threads and a CPU limit of 12) was not needed.
- **Why a bridge container.** Rootless Docker's networks (`172.17.0.0/16`, `172.18.0.0/16`) overlap this laptop's own addresses, so pods cannot reach any host IP. A `socat` user service exposes Ollama on a Unix socket, and a small `alpine/socat` container on the `kind` network at the fixed address `172.18.0.100` forwards TCP to that socket. Setup and limits: `docs/ollama-local.md`.

**Bugs found and fixed on the live cluster (2026-12-07):**

| Problem | Effect | Fix |
|---|---|---|
| `k8s/overlays/local` had no `namespace:` | Overlay-only resources (gateway HPA, the Ollama NetworkPolicies) were created in `default`, so they never applied | `namespace: idea-validator` in the overlay; stray objects in `default` deleted |
| Scorer returned `502` when the hosted fallback failed after a local abstention | One hosted error lost a score the local model had already given | Keep the local abstention (metric reason `hosted_failed_kept_local`) |
| Ollama has no `/health` | Scorer never became ready | Readiness falls back to `/v1/models` on `404` |
| Product Hunt API answers only `POST` | Scout got `404` | GraphQL `POST` mode in M5 for allow-listed hosts |
| Jenkins base image `2.479` too old for the pinned plugins | Jenkins image did not build | `jenkins/jenkins:2.580.3-lts-jdk21` |
| `scripts/check_eval.sh` changed directory before reading a relative path | The Jenkins nightly evaluation gate could not find its input | Resolve paths against the caller's directory first |
| Evaluation run ids reused across runs | Per-run budget carried over; 19 ideas failed in one run | UTC stamp in every evaluation run id |
| GHCR intermittently answers a push with `denied` | Jenkins builds 1 and 2 failed in Push (a different image each time; a manual retry of the same push worked) | `scripts/push_images.sh` retries a push up to 3 times |
| The seven Part B deployments (`critic`, `gateway`, `ideation`, `orchestrator`, `scorer`, `ui`, `validators`) had no `imagePullSecrets` | The kubelet pulled the private GHCR images anonymously (`401`); earlier deploys only worked because images were side-loaded into kind. Jenkins build 3 timed out on exactly these seven and rolled back | `imagePullSecrets: ghcr-pull` added to all seven |

## 6. Reboot Recovery and the Pipeline With Tests (2026-12-10)

**Reboot.** After the laptop restarted on 2026-12-09 the cluster did not come back by itself. The node was `NotReady` for about 18 hours, so the scheduled jobs of 2026-12-09/10 failed with `DeadlineExceeded` (no code fault). Five separate problems had to be fixed by hand: Ollama and its socket bridge are transient user units and were gone, containerd inside the kind node hung, `kb` was stuck in `Init:CrashLoopBackOff` (its init container could not overwrite files left in the old pod's `emptyDir`), a stale hostPort DNAT rule for the dead ingress pod made `localhost:8080` return an empty reply, and ingress-nginx crash-looped with "too many open files" (`fs.inotify.max_user_instances` was 128; raising it to 512 needs `sudo`). `scripts/local_recover.sh` (also `make recover`) now does the first four in order and is safe to repeat; it prints the `sysctl` command for the fifth. Symptoms and causes are listed in `docs/ollama-local.md` ("After a reboot"). **The script was tested by a second, unplanned reboot the same afternoon** (during evaluation run 5): `scripts/local_recover.sh` restarted Ollama and the bridge, restarted the hung containerd, recreated the stuck `kb` pod and the interrupted evaluation pod, removed one stale hostPort rule, and `localhost:8080` and `/api/health` answered `200` after `45 s`; the inotify limit had survived the reboot (`/etc/sysctl.d`). The evaluation was then started again from the beginning.

**Pipeline with tests (`SKIP_TESTS=false`).** Earlier Jenkins runs on this laptop skipped the unit-test stage to save time. On 2026-12-10 the full pipeline ran with tests:

| Build | Commit | Result | Cause / notes |
|---|---|---|---|
| 5 | `chore/audit-fixes` | aborted | The Jenkins init script threw (`UnsupportedOperationException`: it removed credentials while iterating them), so the job stayed on the old branch. Fixed in the script; the job now builds `chore/followup-fixes` |
| 6 | `baee9ad` | **failed** (Unit tests) | 20 of 21 suites passed; `services/kb` could not install its dependencies: `OSError: [Errno 28] No space left on device`. The laptop disk was full (`3.1 GB` free of `468 GB`); removing six old local image tags freed it to `12 GB` |
| 7 | `baee9ad` | **SUCCESS** in `31.6 min` | Unit tests `21/21` suites, 16 images built and pushed, migrations, deploy (all 14 deployments rolled out), smoke `15/15` |
| 8 | `012877d` | **SUCCESS** in `7.8 min` | Skeptic told the claim is disputed (challenge fix 2) |
| 9 | `602d5ae` | **SUCCESS** in `8.1 min` | Skeptic asked per evidence item for a contradicting fact (fix 3) |
| 10 | `be62625` | **SUCCESS** in `7.6 min` | Echo filter only drops verbatim echoes (fix 4) |
| 11 | `6048da5` | **SUCCESS** in `8.6 min` | Critic fetches each claim's evidence with the claim as query (fix 5); first live challenge that lowers a score (UI §2, U8) |

Builds 8–11 were started by the 2-minute SCM poll (build 8 by hand). Each ran the unit tests (`21/21` suites), rebuilt and pushed the 16 images, deployed and passed the smoke test. Build 7 took longer mainly because the `evaluation` image re-downloaded its Python dependencies (about 9 minutes, 06:48–06:57 UTC); the cause of that cache miss was not investigated.

**Challenge path fixes found on the live cluster (2026-12-10):**

| Problem | Effect | Fix |
|---|---|---|
| Orchestrator mapped every accepted objection to `competition` and sent the Skeptic the claim as the idea | A challenge to any other dimension changed the wrong score | The challenged dimension comes from the request (UI sends it) or is matched from the card's reasons (`resolve_challenge_dimension`, `422` if unknown); the Skeptic gets the stored idea text |
| The 7B Skeptic, given `FOCUS CLAIM: <claim>`, returned the claim itself as its objection | Nothing a user challenged could ever lower a score | The Skeptic is asked, per evidence item, for a fact that contradicts the disputed claim (tested against Ollama at temperature 0 on the live evidence before deploying) |
| Objections that echo the claim | An echo "supported" by evidence would lower the score for agreeing with the claim | `restates_claim` drops objections whose words are (almost) all the claim's (threshold `0.95`; at `0.6` it also dropped a real rebuttal, which reuses the claim's nouns) |
| Critic fetched `/evidence/{id}` without context | It judged claims against a different 300-character quote of the chunk than the one cited (live: Shire's camera sentences instead of its staff-scheduling sentence) and rejected correct objections | `kb /evidence/{id}?q=` picks the quote with the same rule as `/search`; the Critic passes each claim as `q` |

Lesson: the image builds and the test venvs need several GB of free disk; with a near-full disk the pipeline fails in the first stage that downloads a large wheel (`torch`).
