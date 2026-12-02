# ideation (M8, Part B)

Idea generator debate (Ideator, Gap Analyst, Skeptic), `POST /debate`. Calls kb, analyst, critic, scorer/LLM.

Not implemented yet. To add it:

1. `cp -r services/_template/. services/ideation/` and rename `"template"` in `src/main.py`
   (`create_app("ideation", ...)` gives `/health`, `/ready`, `/metrics`); set `ARG SERVICE=ideation` in
   both Dockerfile stages; pin `requirements.txt`; write `tests/`.
2. `cp -r k8s/base/apps/_template k8s/base/apps/ideation && sed -i 's/__NAME__/ideation/g' k8s/base/apps/ideation/*.yaml`,
   add only the `app-secrets` keys it needs, then append `  - ideation` to `k8s/base/apps/kustomization.yaml`.
3. Add it to `docker-compose.yml` below `# ---- Part B services below ----` (container port 8000).

CI (`.github/workflows/pr-checks.yml`), `scripts/*.sh` and the `Jenkinsfile` discover
`services/ideation/Dockerfile` and `services/ideation/pytest.ini` automatically: no other file changes.
Schemas: `libs/contracts`. Internet/LLM only through `tools`
(`libs/common/common/llm.py`, `fetch_via_tools`).

