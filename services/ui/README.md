# ui (M1, Part B)

React 18 + TypeScript + Vite web app, served by `nginxinc/nginx-unprivileged:1.27-alpine` on
port **8080**. Not implemented yet.

Platform hooks already in place:

- CI job `ui-tests` skips (success) until `services/ui/package.json` exists; then it runs
  `npm ci`, `npm run lint`, `npm run typecheck --if-present`, `npm test -- --run`, `npm run build`.
- `scripts/build_images.sh` / CI / Jenkins build `services/ui/Dockerfile` automatically
  (build context = repo root, so `COPY services/ui/...`).
- Ingress `ui`: `/` → Service `ui` port **80** (targetPort 8080); `/api` → gateway.
- NetworkPolicies: `ui-to-gateway` (ui may only call the gateway) and
  `allow-ingress-controller` (ingress-nginx → ui:8080).

Kubernetes manifest: copy `k8s/base/apps/_template`, then change for the UI:
- labels `app: ui`, **`tier: edge`** (not `app`: the UI must not get `allow-internal`);
- containerPort 8080, probes on `/` (or a static `/health`), drop the prometheus annotations;
- Service `port: 80, targetPort: 8080`; `readOnlyRootFilesystem` needs an emptyDir at `/tmp`
  (nginx-unprivileged writes its pid/cache there);
- runtime API URL from `/config.json` (ConfigMap-mounted, nothing baked into the image).
Append `  - ui` to `k8s/base/apps/kustomization.yaml`.
