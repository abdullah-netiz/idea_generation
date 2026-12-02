# gateway (M1, Part B)

Public API: auth (JWT, `JWT_SECRET` from `app-secrets`), rate limits, request validation, SSE run events (Redis `run:<id>`). Calls profile, orchestrator, agentops.

Not implemented yet. To add it:

1. `cp -r services/_template/. services/gateway/` and rename `"template"` in `src/main.py`
   (`create_app("gateway", ...)` gives `/health`, `/ready`, `/metrics`); set `ARG SERVICE=gateway` in
   both Dockerfile stages; pin `requirements.txt`; write `tests/`.
2. `cp -r k8s/base/apps/_template k8s/base/apps/gateway && sed -i 's/__NAME__/gateway/g' k8s/base/apps/gateway/*.yaml`,
   add only the `app-secrets` keys it needs, then append `  - gateway` to `k8s/base/apps/kustomization.yaml`.
3. Add it to `docker-compose.yml` below `# ---- Part B services below ----` (container port 8000).

CI (`.github/workflows/pr-checks.yml`), `scripts/*.sh` and the `Jenkinsfile` discover
`services/gateway/Dockerfile` and `services/gateway/pytest.ini` automatically: no other file changes.
Schemas: `libs/contracts`. Internet/LLM only through `tools`
(`libs/common/common/llm.py`, `fetch_via_tools`).

Platform hooks already in place: Ingress `api` routes `/api/*` to `gateway:8000` (prefix removed);
NetworkPolicies `gateway-from-ui` and `allow-ingress-controller`; optional HPA component
`k8s/components/gateway-hpa` (enable it in `k8s/overlays/local/kustomization.yaml`).
`scripts/smoke_test.sh` and `scripts/load.sh` run a validate run through the gateway as soon as
`deploy/gateway` exists (client code in `scripts/lib.sh` → `gateway_client_py`; adjust there if
the API differs).
