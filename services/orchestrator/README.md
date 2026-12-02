# orchestrator (M3, Part B)

Discover / validate state machines, budgets, approvals, what-if, challenge. Calls analyst, kb, scouts, ideation, validators, verdict, critic, profile, agentops.

Not implemented yet. To add it:

1. `cp -r services/_template/. services/orchestrator/` and rename `"template"` in `src/main.py`
   (`create_app("orchestrator", ...)` gives `/health`, `/ready`, `/metrics`); set `ARG SERVICE=orchestrator` in
   both Dockerfile stages; pin `requirements.txt`; write `tests/`.
2. `cp -r k8s/base/apps/_template k8s/base/apps/orchestrator && sed -i 's/__NAME__/orchestrator/g' k8s/base/apps/orchestrator/*.yaml`,
   add only the `app-secrets` keys it needs, then append `  - orchestrator` to `k8s/base/apps/kustomization.yaml`.
3. Add it to `docker-compose.yml` below `# ---- Part B services below ----` (container port 8000).

CI (`.github/workflows/pr-checks.yml`), `scripts/*.sh` and the `Jenkinsfile` discover
`services/orchestrator/Dockerfile` and `services/orchestrator/pytest.ini` automatically: no other file changes.
Schemas: `libs/contracts`. Internet/LLM only through `tools`
(`libs/common/common/llm.py`, `fetch_via_tools`).

The evaluation Job (`jobs/evaluation`, `k8s/base/jobs/eval-job.yaml`) calls
`POST http://orchestrator:8000/runs/validate?sync=true` and expects a `Verdict`.
