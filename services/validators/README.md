# validators (M9, Part B)

Validation agents: `POST /score-all`, `POST /score/{dimension}`. Calls kb, analyst, scorer.

Not implemented yet. To add it:

1. `cp -r services/_template/. services/validators/` and rename `"template"` in `src/main.py`
   (`create_app("validators", ...)` gives `/health`, `/ready`, `/metrics`); set `ARG SERVICE=validators` in
   both Dockerfile stages; pin `requirements.txt`; write `tests/`.
2. `cp -r k8s/base/apps/_template k8s/base/apps/validators && sed -i 's/__NAME__/validators/g' k8s/base/apps/validators/*.yaml`,
   add only the `app-secrets` keys it needs, then append `  - validators` to `k8s/base/apps/kustomization.yaml`.
3. Add it to `docker-compose.yml` below `# ---- Part B services below ----` (container port 8000).

CI (`.github/workflows/pr-checks.yml`), `scripts/*.sh` and the `Jenkinsfile` discover
`services/validators/Dockerfile` and `services/validators/pytest.ini` automatically: no other file changes.
Schemas: `libs/contracts`. Internet/LLM only through `tools`
(`libs/common/common/llm.py`, `fetch_via_tools`).

