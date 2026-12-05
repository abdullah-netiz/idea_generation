# Jenkins (delivery pipeline)

The pipeline is the `Jenkinsfile` in the repository root:
Checkout → Unit tests → Build → Push (ghcr.io) → Migrate → Deploy → Smoke → Nightly eval (timer only).
On failure it runs `scripts/rollback.sh` for whatever this build deployed and prints
`Pipeline failed, nothing promoted`. Triggers: poll SCM every 2 minutes and a nightly run (~02:00).

Jenkins runs in Docker on the same machine as minikube. It uses the host's Docker daemon
(socket mount) to build images and to run the Python test suites in a `python:3.12.8-slim`
container, and `kubectl` with a kubeconfig credential to deploy.

## 1. Build and start Jenkins

```bash
docker build -t idea-gen-jenkins:local jenkins/
docker volume create jenkins_home
```

Linux (host network, so the minikube API server address in your kubeconfig just works):

```bash
docker run -d --name jenkins --restart unless-stopped --network host \
  -v jenkins_home:/var/jenkins_home \
  -v /var/run/docker.sock:/var/run/docker.sock \
  --group-add "$(stat -c %g /var/run/docker.sock)" \
  idea-gen-jenkins:local
```

Windows / macOS (Docker Desktop):

```bash
docker run -d --name jenkins --restart unless-stopped -p 8080:8080 \
  -v jenkins_home:/var/jenkins_home \
  -v /var/run/docker.sock:/var/run/docker.sock \
  --group-add 0 \
  idea-gen-jenkins:local
```

(On Docker Desktop the socket is owned by root:root, hence `--group-add 0`. If `docker ps`
inside the container still says "permission denied", run the container with `-u root` —
acceptable for a local, single-user setup only.)

Check: `docker exec jenkins docker ps && docker exec jenkins kubectl version --client`.

Important: keep the container name/hostname default (do not set `--hostname`). The unit-test
and eval-check stages use `docker run --volumes-from "$(hostname)"` to share the workspace
(`/var/jenkins_home/workspace/...`) with the Python container.

## 2. Unlock and plugins (human step)

1. `docker logs jenkins` → copy the initial admin password → open http://localhost:8080.
2. "Select plugins to install" → choose **none** (the image already has workflow-aggregator,
   git, credentials-binding, pipeline-stage-view, timestamper) → create the admin user.

## 3. Give Jenkins access to minikube

Start minikube so its API certificate is also valid for `host.docker.internal`:

```bash
MINIKUBE_FLAGS="--apiserver-names=host.docker.internal" ./scripts/minikube_up.sh
# (or: minikube start --cni=calico ... --apiserver-names=host.docker.internal)
```

Export a self-contained kubeconfig (certificates embedded):

```bash
kubectl config view --minify --flatten --context minikube > kubeconfig-minikube.yaml
```

- Linux with `--network host`: use the file as is.
- Docker Desktop: edit `server:` in the file from `https://127.0.0.1:<port>` to
  `https://host.docker.internal:<port>` (same port). If minikube was started without
  `--apiserver-names=host.docker.internal`, either restart it with that flag, or — local only —
  replace `certificate-authority-data:` with `insecure-skip-tls-verify: true`.
- Alternative: `minikube start --listen-address=0.0.0.0` and point `server:` at the host IP.

Test from inside the container:
`docker cp kubeconfig-minikube.yaml jenkins:/tmp/kc && docker exec -e KUBECONFIG=/tmp/kc jenkins kubectl get nodes`
(then `docker exec jenkins rm /tmp/kc`). The file is git-ignored (`kubeconfig*`); never commit it.

## 4. Credentials (human step)

Manage Jenkins → Credentials → System → Global → Add:

| ID | Kind | Value |
|----|------|-------|
| `ghcr-token` | Username with password | GitHub username + a classic PAT with `write:packages` (and `read:packages`) |
| `kubeconfig-minikube` | Secret file | `kubeconfig-minikube.yaml` from step 3 |

The cluster also needs the Secret `app-secrets` (and `ghcr-pull` if the packages stay private);
see the message printed by `scripts/minikube_up.sh`.

## 5. Pipeline job

New Item → name `idea-validator` → **Pipeline** →
- Pipeline: *Pipeline script from SCM* → Git → repository URL
  `https://github.com/abdullah-netiz/idea_generation.git` (add a credential if the repo is private)
- Branch specifier: `*/part-a` at first (nothing is on `main` yet); Part B switches it to `*/main`
  at release.
- Script path: `Jenkinsfile`.
- Save → **Build Now** once (this registers the `pollSCM`/`cron` triggers and the parameters).

Parameters: `SKIP_TESTS` (skip the test stage), `RUN_EVAL` (run the eval stage outside the timer).

## 6. What each stage needs

| Stage | Needs |
|-------|-------|
| Unit tests | docker socket; pulls `python:3.12.8-slim`; installs requirements (slow first time: CPU torch for kb) |
| Build / Push | docker socket; `ghcr-token` |
| Migrate / Deploy / Smoke | `kubeconfig-minikube`; namespace `idea-validator` with `app-secrets` |
| Nightly eval | Part B orchestrator (`/runs/validate?sync=true`); `eval/results/baseline.json` |

Screenshots for the report: one green and one failing run (stage view), a rollback in the log.
