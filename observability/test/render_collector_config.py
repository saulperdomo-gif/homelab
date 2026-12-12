#!/usr/bin/env python3
"""Render the collector config from values/otel-collector.yaml into a standalone file,
pointing exporters at the compose service names. Same pipeline as the Helm install."""
import sys, yaml
v = yaml.safe_load(open(sys.argv[1]))["config"]
for k in [k for k, x in v["receivers"].items() if x is None]:
    del v["receivers"][k]
v["receivers"]["otlp"]["protocols"]["grpc"]["endpoint"] = "0.0.0.0:4317"
v["receivers"]["otlp"]["protocols"]["http"]["endpoint"] = "0.0.0.0:4318"
v["exporters"]["otlp/tempo"]["endpoint"] = "tempo:4317"
v["exporters"]["otlphttp/loki"]["endpoint"] = "http://loki:3100/otlp"
v["exporters"]["prometheusremotewrite"]["endpoint"] = "http://prometheus:9090/api/v1/write"
v["extensions"] = {"health_check": {"endpoint": "0.0.0.0:13133"}}
v["service"]["extensions"] = ["health_check"]
# k8s_attributes is defined by the Helm chart preset; there is no Kubernetes in this rehearsal
for p in v["service"]["pipelines"].values():
    p["processors"] = [x for x in p["processors"] if x != "k8s_attributes"]
print(yaml.safe_dump(v, sort_keys=False))
