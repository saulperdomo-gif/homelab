#!/usr/bin/env bash
# Idempotent installer. Override with env vars, e.g.  INSTALL_PROM=0 PROM_RW=http://prom.mon:9090/api/v1/write ./install.sh
set -euo pipefail
cd "$(dirname "$0")"
NS=observability
INSTALL_PROM=${INSTALL_PROM:-1}; INSTALL_LOKI=${INSTALL_LOKI:-1}; INSTALL_TEMPO=${INSTALL_TEMPO:-1}
PROM_RW=${PROM_RW:-http://kps-prometheus.$NS.svc:9090/api/v1/write}
LOKI_OTLP=${LOKI_OTLP:-http://loki.$NS.svc:3100/otlp}
TEMPO_OTLP=${TEMPO_OTLP:-tempo.$NS.svc:4317}

helm repo add open-telemetry https://open-telemetry.github.io/opentelemetry-helm-charts >/dev/null
helm repo add grafana https://grafana.github.io/helm-charts >/dev/null
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts >/dev/null
helm repo update >/dev/null

kubectl apply -f manifests/00-namespaces.yaml

[ "$INSTALL_PROM"  = 1 ] && helm upgrade --install kps prometheus-community/kube-prometheus-stack -n $NS -f values/kube-prometheus-stack.yaml --wait --timeout 10m
[ "$INSTALL_LOKI"  = 1 ] && helm upgrade --install loki grafana/loki -n $NS -f values/loki.yaml --wait --timeout 10m
[ "$INSTALL_TEMPO" = 1 ] && helm upgrade --install tempo grafana/tempo -n $NS -f values/tempo.yaml --wait --timeout 10m

helm upgrade --install otel-operator open-telemetry/opentelemetry-operator -n $NS -f values/otel-operator.yaml --wait --timeout 10m
helm upgrade --install otel-collector open-telemetry/opentelemetry-collector -n $NS -f values/otel-collector.yaml \
  --set-string config.exporters.prometheusremotewrite.endpoint="$PROM_RW" \
  --set-string config.exporters.otlphttp/loki.endpoint="$LOKI_OTLP" \
  --set-string config.exporters.otlp/tempo.endpoint="$TEMPO_OTLP" --wait --timeout 5m

kubectl apply -f manifests/10-instrumentation.yaml   # needs the operator CRD + webhook from above
kubectl -n demo create configmap demo-app-code --from-file=app.py=app/app.py --dry-run=client -o yaml | kubectl apply -f -
kubectl apply -f manifests/20-demo-app.yaml -f manifests/30-loadgen.yaml
python3 dashboards/build.py | kubectl apply -f -

cat <<MSG
Done. Grafana:  kubectl -n $NS port-forward svc/kps-grafana 3000:80   (admin/admin) -> http://localhost:3000
Dashboard: "demo-app RED". Explore > Tempo for traces, Loki for logs.
MSG
