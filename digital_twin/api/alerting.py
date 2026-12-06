"""Dependency-free alert rule evaluation for testing (Phase 5 owned).

Evaluates the ALERT_CATALOG rules against synthetic metric series without
Prometheus. Used by tests to verify each alert fires/doesn't-fire correctly.
Not a production alert engine — Alertmanager+Prometheus own that role.
"""
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True)
class AlertRule:
    name: str
    severity: Literal["critical", "warning"]
    expr: Callable[[dict[str, float]], bool]  # predicate over metric snapshot
    window_seconds: int
    description: str = ""


# Metric snapshot = {metric_name{labels}: value} flattened for testing.
def _m(metrics: dict, name: str, **labels) -> float:
    key = name
    if labels:
        key += "{" + ",".join(f'{k}="{v}"' for k, v in sorted(labels.items())) + "}"
    return metrics.get(key, 0.0)


# The 13 catalog rules as testable predicates.
RULES: list[AlertRule] = [
    AlertRule("ServiceUnavailable", "critical",
              lambda m: any(v == 0 for k, v in m.items()
                            if k.startswith("up{")), 120,
              "any scrape target down"),
    AlertRule("ElevatedErrorRate", "warning",
              lambda m: _m(m, "http_5xx_ratio") > 0.05, 300,
              "5xx ratio >5%"),
    AlertRule("ExcessiveLatency", "warning",
              lambda m: _m(m, "http_latency_p95") > 2.0, 300,
              "p95 >2s"),
    AlertRule("HighCpuUtilization", "warning",
              lambda m: _m(m, "container_cpu_ratio") > 0.85, 600,
              "cpu >85%"),
    AlertRule("HighMemoryUtilization", "warning",
              lambda m: _m(m, "container_mem_ratio") > 0.90, 600,
              "mem >90%"),
    AlertRule("StorageCapacityWarning", "warning",
              lambda m: _m(m, "pvc_usage_ratio") > 0.80, 900,
              "PVC >80%"),
    AlertRule("DatabaseUnavailable", "critical",
              lambda m: _m(m, "pg_up") == 0, 120,
              "postgres down"),
    AlertRule("CacheUnavailable", "critical",
              lambda m: _m(m, "redis_up") == 0, 120,
              "redis down"),
    AlertRule("ModelInferenceFailure", "warning",
              lambda m: _m(m, "ml_inference_error_ratio") > 0.10, 300,
              "inference errors >10%"),
    AlertRule("SimulationExecutionFailure", "warning",
              lambda m: _m(m, "twin_job_failure_ratio") > 0.20, 600,
              "twin job failures >20%"),
    AlertRule("SimulationResourceViolation", "warning",
              lambda m: _m(m, "twin_resource_utilization_ratio") > 1.0, 300,
              "twin resource over-limit"),
    AlertRule("EventProcessingDelay", "warning",
              lambda m: _m(m, "twin_event_rate_drop") > 0.50, 900,
              "event rate dropped >50%"),
    AlertRule("MonitoringServiceFailure", "warning",
              lambda m: any(v == 0 for k, v in m.items()
                            if "prometheus" in k or "grafana" in k), 300,
              "monitoring stack down"),
]


@dataclass
class AlertInstance:
    rule: str
    severity: str
    value: float
    labels: dict[str, str] = field(default_factory=dict)
    resolved: bool = False


def evaluate(metrics: dict[str, float]) -> list[AlertInstance]:
    """Evaluate all rules against a synthetic metric snapshot."""
    firing = []
    for rule in RULES:
        try:
            if rule.expr(metrics):
                firing.append(AlertInstance(
                    rule=rule.name, severity=rule.severity,
                    value=1.0, labels={"source": "synthetic-test"}))
        except Exception:
            continue
    return firing


def group_alerts(alerts: list[AlertInstance]) -> dict[str, list[AlertInstance]]:
    """Group by (severity, rule) — mirrors Alertmanager group_by."""
    groups: dict[str, list[AlertInstance]] = {}
    for a in alerts:
        groups.setdefault(f"{a.severity}:{a.rule}", []).append(a)
    return groups


def dedup_alerts(alerts: list[AlertInstance]) -> list[AlertInstance]:
    """Dedup identical (rule,severity,labels) fingerprints."""
    seen = set()
    out = []
    for a in alerts:
        fp = (a.rule, a.severity, tuple(sorted(a.labels.items())))
        if fp not in seen:
            seen.add(fp)
            out.append(a)
    return out
