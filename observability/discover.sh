#!/usr/bin/env bash
# Step 1: what does the lab already run? Read-only.
set -uo pipefail
echo "== context / nodes";   kubectl config current-context; kubectl get nodes -o wide
echo "== helm releases";     helm version --short; helm list -A
echo "== storage / ingress"; kubectl get storageclass; kubectl get ingressclass 2>/dev/null
echo "== relevant CRDs";     kubectl get crd 2>/dev/null | grep -E 'monitoring.coreos|opentelemetry|cert-manager' || echo "(none)"
echo "== observability workloads (by name)"
kubectl get deploy,sts,ds -A 2>/dev/null | grep -i -E 'prometheus|grafana|loki|tempo|jaeger|otel|alloy|promtail|fluent|victoria|mimir' || echo "(none found)"
echo "== services that look like backends"
kubectl get svc -A 2>/dev/null | grep -i -E 'prometheus|grafana|loki|tempo|jaeger' || echo "(none found)"
cat <<'MSG'

Decide per backend: reuse (set INSTALL_<X>=0 and point the collector at it) or install.
  Prometheus must accept remote write: --web.enable-remote-write-receiver (or enableRemoteWriteReceiver in the operator CR)
  Loki must be >= 3.0 with limits_config.allow_structured_metadata: true  (native /otlp endpoint)
MSG
