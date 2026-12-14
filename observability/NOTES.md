# OpenTelemetry in the home lab: notes

## Read this first: what is and isn't verified

| Piece | Status |
|---|---|
| Collector config (the `config:` block in `values/otel-collector.yaml`) | **Verified.** `otelcol-contrib validate` passed on v0.116.1, and it ran end to end. |
| App + auto-instrumentation -> collector -> Prometheus / Loki / Tempo -> Grafana | **Verified locally in Docker** (`test/run.sh`), using the same collector pipeline. Screenshots in `docs/`. |
| Helm installs (`install.sh`), operator `Instrumentation` injection, k8s manifests | **Not run.** The sandbox I built this in had no access to your cluster and blocked the Helm chart repos. Expect small fixes on first run (see "Likely first-run snags"). |
| "What does the lab already run?" | **Not done.** The repo was empty and I couldn't reach your cluster. Run `./discover.sh` and decide per backend: reuse or install. |

## First real install (2026-12-12, k3s 1.37, 3 nodes)
Installed and verified: traces, logs and RED metrics for demo-app. Versions are pinned in `install.sh`. Where this differs from the sections below, this is current.
- Loki and Tempo come from the `grafana-community` chart repo (the old Loki chart is now for Enterprise, the old Tempo chart is deprecated).
- Loki: rules sidecar off (it could read every Secret), 7-day retention.
- Grafana: namespaced Role instead of ClusterRole; password is generated (Secret `kps-grafana`), not `admin`.
- kube-state-metrics skips Secrets and ConfigMaps; control-plane scrapes off for k3s; Prometheus has a 5Gi volume.
- Collector: `memory_limiter` stays ahead of the chart's `k8s_attributes` processor.
- Dashboard trace table uses `with (most_recent=true)`.

## What was deployed (namespace `observability`, app in `demo`)

| Component | How | Role |
|---|---|---|
| kube-prometheus-stack (`kps`) | Helm, `values/kube-prometheus-stack.yaml` | Prometheus (remote-write receiver on) + Grafana with Loki/Tempo datasources cross-linked |
| Loki (single binary) | Helm `grafana/loki` | Logs, native OTLP ingest at `/otlp` |
| Tempo (single binary) | Helm `grafana/tempo` | Traces, OTLP gRPC `:4317` |
| OpenTelemetry Operator | Helm, no cert-manager | Only for the `Instrumentation` CRD + injection webhook |
| OpenTelemetry Collector (`otel-collector`) | Helm, official chart, contrib image | The one gateway everything sends to |
| `demo-app` (Flask) | `manifests/20-demo-app.yaml` | **No OTel code.** One annotation enables the Python auto-instrumentation |
| `loadgen` | `manifests/30-loadgen.yaml` | curl loop against `/checkout` |
| Dashboard "demo-app RED" | `dashboards/build.py` -> ConfigMap | Rate, Errors, p95 Duration, trace table, logs |

Run: `./discover.sh`, then `./install.sh`, then
`kubectl -n observability port-forward svc/kps-grafana 3000:80` (user `admin`; password in the `kps-grafana` Secret).
To reuse existing backends: `INSTALL_PROM=0 PROM_RW=... LOKI_OTLP=... TEMPO_OTLP=... ./install.sh`
(Prometheus needs the remote-write receiver on; Loki must be 3.x with `allow_structured_metadata: true`.)
Local rehearsal with no cluster: `test/run.sh` (needs Docker), Grafana at `localhost:3000`.

Data flow:

```
demo-app (auto-instrumented SDK) --OTLP/HTTP :4318--> otel-collector
   traces  -> Tempo (OTLP gRPC)          \-> spanmetrics connector -> RED metrics
   metrics -> Prometheus (remote write)  <-/
   logs    -> Loki (OTLP/HTTP)
```

## Collector config, line by line (`values/otel-collector.yaml`)

**Chart settings**
- `fullnameOverride: otel-collector`: stable Service name `otel-collector`, which the Instrumentation CR points at.
- `mode: deployment`: one central **gateway** pod (vs `daemonset` = per-node **agent**).
- `image.repository` + `command.name: otelcol-contrib`: the *contrib* distribution is required for `attributes`, `resource`, `spanmetrics` and `prometheusremotewrite`. The core build lacks them.
- `presets.kubernetesAttributes`: the chart injects a `k8sattributes` processor and the RBAC it needs, tagging telemetry with pod, namespace and node.
- `ports.*: enabled: false`: closes the Jaeger/Zipkin ports the chart opens by default.

**`receivers`**
- `jaeger/prometheus/zipkin: null`: deletes the chart's default receivers (Helm merges maps; `null` removes a key).
- `otlp.protocols.grpc/http` on `${env:MY_POD_IP}`: the only way in. gRPC `:4317`, HTTP `:4318` (the Python auto-instrumentation uses HTTP).

**`processors`** (run in listed order)
- `memory_limiter`: sheds load at 80% of the container limit instead of being OOM-killed. Always first.
- `resource/env`: *resource*-level attributes (describe the service/pod): upserts `deployment.environment.name=homelab`.
- `attributes/scrub`: *span / log record*-level attributes: deletes auth/cookie headers (so secrets never reach storage) and stamps `lab.pipeline=otel-gateway`.
- `batch`: groups telemetry into 8192-item or 5 s batches before export. Fewer, bigger requests.
- `k8sattributes` (from the preset, not written in the file): enriches with Kubernetes metadata.

**`connectors.spanmetrics`**: a connector is an exporter in one pipeline and a receiver in another.
It consumes spans and emits `traces_span_metrics_calls_total` and `traces_span_metrics_duration_milliseconds_*`. Those give Rate, Errors (`status_code=STATUS_CODE_ERROR`) and Duration with no app metrics code.
`buckets` sets histogram boundaries, `dimensions` adds labels (keep these few: cardinality), and `metrics_flush_interval` sets how often it emits.

**`exporters`**
- `debug`: defined but unused. Add it to a pipeline's exporters to print to the collector log.
- `otlp/tempo`: gRPC to Tempo, `insecure` since it's in-cluster.
- `otlphttp/loki`: Loki's native OTLP endpoint (`/otlp`). `trace_id`/`span_id` land as structured metadata, which is what makes log<->trace links work.
- `prometheusremotewrite`: *pushes* to Prometheus's `/api/v1/write`. `resource_to_telemetry_conversion` turns resource attributes (e.g. `service.name`) into metric labels.

**`service.pipelines`**: wiring: `receivers -> processors -> exporters`
- `traces`: otlp -> memory_limiter, resource/env, attributes/scrub, batch -> **Tempo and spanmetrics** (fan-out).
- `metrics`: **otlp and spanmetrics** (fan-in) -> memory_limiter, resource/env, batch -> Prometheus.
- `logs`: otlp -> same processors -> Loki.

## Things found while testing
1. **Python logs**: with the current Python distro (0.67b1), setting `OTEL_PYTHON_LOGGING_AUTO_INSTRUMENTATION_ENABLED=true` made logs silently not export. Removing it fixed it (the new `opentelemetry-instrumentation-logging` handles it). The CR therefore omits it. If you see no logs with an *older* operator-bundled Python image, add that env var back under `spec.python.env`.
2. The operator injects `PYTHONPATH` into the container, which would affect `pip` too, so the Deployment runs `env -u PYTHONPATH pip install ...` first.
3. `ghcr.io` image blobs were blocked in my sandbox, so local tests used the Docker Hub mirror `otel/opentelemetry-collector-contrib`. In your lab, either works.

## Likely first-run snags (untested part)
- Chart repos are unpinned. After a good install, pin versions with `helm list -n observability` and add `--version`.
- `otel-collector` chart: if it complains about `command.name` or the image, check that chart version's README (these fields have moved between versions).
- Operator webhook: if `kubectl apply -f manifests/10-instrumentation.yaml` fails with a webhook/TLS error, wait ~30 s for the operator pod and re-run.
- `install.sh` runs `pip install` in the app pod at startup, so the first `demo-app` readiness takes about 30 s.
- Loki chart schema changes often; if it rejects `values/loki.yaml`, compare with the chart's `single-binary` example.
- Grafana datasource strings use `$${...}` (escaped `$`); if links look literal, check the rendered datasource ConfigMap.
