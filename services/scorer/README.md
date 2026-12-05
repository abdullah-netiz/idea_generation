# scorer (M10, Part B)

Fine-tuned scoring model: pod with a `llama-server` container (llama.cpp, `-m /models/scorer-q4.gguf`) plus the FastAPI wrapper (`POST /score`). The container running the `idea-gen-scorer` image must be named `scorer` (`scripts/deploy.sh` sets the image by container name).

Not implemented yet. To add it:

1. `cp -r services/_template/. services/scorer/` and rename `"template"` in `src/main.py`
   (`create_app("scorer", ...)` gives `/health`, `/ready`, `/metrics`); set `ARG SERVICE=scorer` in
   both Dockerfile stages; pin `requirements.txt`; write `tests/`.
2. `cp -r k8s/base/apps/_template k8s/base/apps/scorer && sed -i 's/__NAME__/scorer/g' k8s/base/apps/scorer/*.yaml`,
   add only the `app-secrets` keys it needs, then append `  - scorer` to `k8s/base/apps/kustomization.yaml`.
3. Add it to `docker-compose.yml` below `# ---- Part B services below ----` (container port 8000).

CI (`.github/workflows/pr-checks.yml`), `scripts/*.sh` and the `Jenkinsfile` discover
`services/scorer/Dockerfile` and `services/scorer/pytest.ini` automatically: no other file changes.
Schemas: `libs/contracts`. Internet/LLM only through `tools`
(`libs/common/common/llm.py`, `fetch_via_tools`).

Model file: fill `config/models.yaml` (`scorer.gguf_url`, `sha256`), then run the
`model-import` Job (`k8s/base/jobs/model-import-job.yaml`), which downloads it into PVC `models`
(defined in `k8s/base/storage/pvcs.yaml`). Mount PVC `models` read-only at `/models`.
