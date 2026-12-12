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

## Things I found while testing (worth knowing, and good interview stories)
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

## Five talking points

1. **Collector: agent vs gateway.** The collector is a vendor-neutral pipeline: receive, process, export. *Agent* = one per node/pod (DaemonSet/sidecar): cheap local batching, host metadata, survives network blips. *Gateway* = a central Deployment: one place for scrubbing, sampling, routing and credentials to backends. Typical production setup is both: agents forward to a gateway. My lab uses just a gateway because it is one small cluster. I'd add a DaemonSet agent for node-level metadata and log collection.
2. **Semantic conventions.** Standard attribute names (`service.name`, `http.request.method`, `k8s.pod.name`, `db.system`) are what make telemetry from different languages and vendors queryable the same way, and what lets dashboards and spanmetrics work without per-app tweaks. They also evolve (e.g. `http.method` -> `http.request.method`, `deployment.environment` -> `deployment.environment.name`), so pin versions and migrate deliberately. I hit this myself: the spanmetrics dimensions use the old HTTP names Python still emits by default.
3. **Sampling.** Head sampling decides at trace start (cheap, e.g. `parentbased_traceidratio`), but can't know if the trace will error or be slow. Tail sampling in a gateway decides after the whole trace is seen (keep all errors and slow traces, sample the rest) but needs all spans of a trace on the same collector (load-balancing exporter by trace ID) and more memory. Lab: 100%, because traffic is tiny. Production: head-sample modestly in the SDK, tail-sample in the gateway. RED metrics should be computed *before* sampling (spanmetrics sits ahead of any sampler), so the numbers stay accurate.
4. **Swapping backends.** Apps only speak OTLP to the collector. Moving from Tempo to Jaeger/Datadog/Grafana Cloud is an exporter change in one config file with zero app redeploys; you can even dual-export during a migration. That's the lock-in argument for OTel. The Loki hop shows the same: its native OTLP endpoint means no Promtail or log-format glue.
5. **How it fits with Prometheus.** OTel doesn't replace Prometheus; it replaces the *instrumentation and transport*. Prometheus is still the TSDB and the query/alerting engine (PromQL). Here the collector pushes OTLP metrics via remote write (Prometheus also has a native OTLP receiver), and still scrapes infra (node-exporter, kube-state-metrics) the normal pull way. Trade-offs: push vs pull (no automatic `up` health signal for pushed apps), name mapping (dots become underscores, units become suffixes), and cardinality (resource attributes as labels can explode series; be selective). The collector can also scrape Prometheus endpoints, easing migration of old exporters.

## Quick demo script for Monday
1. Dashboard "demo-app RED": point at the errors panel (~6-8% by design) and p95 spikes (the 5% slow path).
2. Click an error trace in the table: 3 spans (server `GET /checkout` -> client call -> server `GET /inventory`).
3. Click the span's log icon: Loki opens filtered by that `trace_id`, with the exact log lines.
4. Show `values/otel-collector.yaml`: one file, three pipelines. Then `kubectl get pod demo-app -o yaml | grep -A3 inject`: the only OTel thing in the workload is an annotation.

Screenshots from my local verification: `docs/01-red-dashboard.png`, `docs/02-trace-with-logs.png`.
