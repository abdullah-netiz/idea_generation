# critic (M12, Part B)

Critic & guardrails: `POST /check`, `POST /sanitize-check`, `POST /input-rail`. Calls kb.

Not implemented yet. To add it:

1. `cp -r services/_template/. services/critic/` and rename `"template"` in `src/main.py`
   (`create_app("critic", ...)` gives `/health`, `/ready`, `/metrics`); set `ARG SERVICE=critic` in
   both Dockerfile stages; pin `requirements.txt`; write `tests/`.
2. `cp -r k8s/base/apps/_template k8s/base/apps/critic && sed -i 's/__NAME__/critic/g' k8s/base/apps/critic/*.yaml`,
   add only the `app-secrets` keys it needs, then append `  - critic` to `k8s/base/apps/kustomization.yaml`.
3. Add it to `docker-compose.yml` below `# ---- Part B services below ----` (container port 8000).

CI (`.github/workflows/pr-checks.yml`), `scripts/*.sh` and the `Jenkinsfile` discover
`services/critic/Dockerfile` and `services/critic/pytest.ini` automatically: no other file changes.
Schemas: `libs/contracts`. Internet/LLM only through `tools`
(`libs/common/common/llm.py`, `fetch_via_tools`).

