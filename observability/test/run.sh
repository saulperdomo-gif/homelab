#!/usr/bin/env bash
# Local end-to-end rehearsal: collector + Prometheus + Loki + Tempo + Grafana in Docker,
# the unmodified app run under opentelemetry-instrument (what the operator injects in k8s).
set -euo pipefail
cd "$(dirname "$0")"
python3 render_collector_config.py ../values/otel-collector.yaml > collector.yaml
docker compose up -d
python3 -m venv .venv && . .venv/bin/activate
pip install -q flask requests opentelemetry-distro opentelemetry-exporter-otlp
opentelemetry-bootstrap -a install >/dev/null
export OTEL_SERVICE_NAME=demo-app OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318 OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf \
       OTEL_LOGS_EXPORTER=otlp OTEL_METRICS_EXPORTER=otlp \
       OTEL_METRIC_EXPORT_INTERVAL=10000 PORT=8080
opentelemetry-instrument python ../app/app.py > app.log 2>&1 &
echo $! > app.pid
sleep 5
for i in $(seq 1 300); do curl -s -o /dev/null http://127.0.0.1:8080/checkout; sleep 0.1; done
echo "traffic sent; app pid $(cat app.pid)"
