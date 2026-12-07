# Monitoring (optional)

M13 already serves a built-in dashboard at `agentops` `GET /dashboard` (no extra install).
For Prometheus + Grafana on minikube:

```bash
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo update
kubectl create namespace monitoring
helm install kps prometheus-community/kube-prometheus-stack --version 66.3.1 \
  -n monitoring -f k8s/monitoring/values-kube-prometheus-stack.yaml
kubectl -n monitoring get pods
```

- Every app pod carries `prometheus.io/scrape: "true"`, `prometheus.io/port: "8000"`,
  `prometheus.io/path: /metrics` (see `k8s/base/apps/_template/deployment.yaml`); the
  `idea-validator-pods` scrape job in the values file keeps exactly those pods.
- NetworkPolicy `allow-monitoring` (k8s/base/network) lets namespace `monitoring` reach port
  8000 of `tier=app` pods. The namespace must be called `monitoring`.
- Grafana: `kubectl -n monitoring port-forward svc/kps-grafana 3000:80`, open
  http://localhost:3000 (user `admin`, password from the values file or `--set`).
  Prometheus: `kubectl -n monitoring port-forward svc/kps-prometheus 9090:9090`.
- Uninstall: `helm -n monitoring uninstall kps && kubectl delete namespace monitoring`.

Useful queries: `sum by (app) (rate(http_requests_total[5m]))`,
`histogram_quantile(0.95, sum by (le, app) (rate(http_request_duration_seconds_bucket[5m])))`
(metric names depend on `libs/common/common/metrics.py`).
