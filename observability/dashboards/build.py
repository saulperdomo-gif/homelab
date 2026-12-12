#!/usr/bin/env python3
"""Builds the 'demo-app RED' Grafana dashboard.
  build.py            -> ConfigMap YAML on stdout (for kubectl apply)
  build.py --json     -> raw dashboard JSON (for the local compose test)"""
import json
import sys

SVC = 'service_name="demo-app",span_kind="SPAN_KIND_SERVER"'
PROM = {"type": "prometheus", "uid": "prometheus"}
LOKI = {"type": "loki", "uid": "loki"}
TEMPO = {"type": "tempo", "uid": "tempo"}


def ts(pid, title, expr, legend, unit, x, y, w=8, h=8):
    return {"id": pid, "type": "timeseries", "title": title, "datasource": PROM,
            "gridPos": {"x": x, "y": y, "w": w, "h": h},
            "fieldConfig": {"defaults": {"unit": unit}, "overrides": []},
            "targets": [{"refId": "A", "datasource": PROM, "expr": expr, "legendFormat": legend}]}


panels = [
    ts(1, "Rate (req/s) by route",
       f'sum by (span_name) (rate(traces_span_metrics_calls_total{{{SVC}}}[2m]))', "{{span_name}}", "reqps", 0, 0),
    ts(2, "Errors (% of requests)",
       f'100 * sum by (span_name) (rate(traces_span_metrics_calls_total{{{SVC},status_code="STATUS_CODE_ERROR"}}[2m]))'
       f' / sum by (span_name) (rate(traces_span_metrics_calls_total{{{SVC}}}[2m]))', "{{span_name}}", "percent", 8, 0),
    ts(3, "Duration p95 (ms)",
       f'histogram_quantile(0.95, sum by (le, span_name) (rate(traces_span_metrics_duration_milliseconds_bucket{{{SVC}}}[2m])))',
       "{{span_name}}", "ms", 16, 0),
    {"id": 4, "type": "table", "title": "Recent traces (click a trace id -> spans -> 'Logs for this span')",
     "datasource": TEMPO, "gridPos": {"x": 0, "y": 8, "w": 24, "h": 8},
     "targets": [{"refId": "A", "datasource": TEMPO, "queryType": "traceql", "limit": 20,
                  "query": '{resource.service.name="demo-app" && status=error} with (most_recent=true)'}]},
    {"id": 5, "type": "logs", "title": "Logs (click trace_id -> opens the trace)",
     "datasource": LOKI, "gridPos": {"x": 0, "y": 16, "w": 24, "h": 10},
     "options": {"showTime": True, "enableLogDetails": True, "wrapLogMessage": True},
     "targets": [{"refId": "A", "datasource": LOKI, "expr": '{service_name="demo-app"}'}]},
]
dash = {"uid": "demo-app-red", "title": "demo-app RED", "tags": ["otel", "demo"],
        "schemaVersion": 39, "version": 1, "refresh": "10s", "time": {"from": "now-15m", "to": "now"},
        "panels": panels}

if "--json" in sys.argv:
    print(json.dumps(dash, indent=2))
else:
    body = json.dumps(dash, indent=2)
    tmpl = open(__file__.rsplit("/", 2)[0] + "/manifests/40-dashboard.yaml.tmpl").read()
    print(tmpl.replace("__JSON__", "\n".join("    " + l for l in body.splitlines())))
