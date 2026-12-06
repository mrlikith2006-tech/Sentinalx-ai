
from digital_twin.api.alerting import (
    RULES,
    AlertInstance,
    dedup_alerts,
    evaluate,
    group_alerts,
)


def test_all_13_rules_defined():
    assert len(RULES) == 13
    names = {r.name for r in RULES}
    expected = {
        "ServiceUnavailable", "ElevatedErrorRate", "ExcessiveLatency",
        "HighCpuUtilization", "HighMemoryUtilization", "StorageCapacityWarning",
        "DatabaseUnavailable", "CacheUnavailable", "ModelInferenceFailure",
        "SimulationExecutionFailure", "SimulationResourceViolation",
        "EventProcessingDelay", "MonitoringServiceFailure"}
    assert names == expected


def test_severity_classification():
    crit = {r.name for r in RULES if r.severity == "critical"}
    warn = {r.name for r in RULES if r.severity == "warning"}
    assert crit == {"ServiceUnavailable", "DatabaseUnavailable",
                    "CacheUnavailable"}
    assert len(warn) == 10


def test_service_down_fires_critical():
    alerts = evaluate({"up{job=\"backend_api\"}": 0.0})
    names = {a.rule for a in alerts}
    assert "ServiceUnavailable" in names
    crit = [a for a in alerts if a.severity == "critical"]
    assert crit


def test_healthy_metrics_no_alerts():
    healthy = {
        "up{job=\"backend_api\"}": 1.0, "pg_up": 1.0, "redis_up": 1.0,
        "http_5xx_ratio": 0.01, "http_latency_p95": 0.5,
        "container_cpu_ratio": 0.4, "container_mem_ratio": 0.5,
        "pvc_usage_ratio": 0.3, "ml_inference_error_ratio": 0.02,
        "twin_job_failure_ratio": 0.05,
        "twin_resource_utilization_ratio": 0.7,
        "twin_event_rate_drop": 0.1,
    }
    alerts = evaluate(healthy)
    assert alerts == []


def test_threshold_boundaries():
    # just under threshold -> no fire
    assert not any(a.rule == "ExcessiveLatency"
                   for a in evaluate({"http_latency_p95": 1.9}))
    # just over -> fires
    assert any(a.rule == "ExcessiveLatency"
               for a in evaluate({"http_latency_p95": 2.1}))


def test_multiple_failures_fire_multiple():
    alerts = evaluate({"pg_up": 0.0, "redis_up": 0.0,
                       "container_cpu_ratio": 0.95})
    names = {a.rule for a in alerts}
    assert {"DatabaseUnavailable", "CacheUnavailable",
            "HighCpuUtilization"} <= names


def test_grouping_and_dedup():
    alerts = [
        AlertInstance("ServiceUnavailable", "critical", 1.0,
                      {"service": "backend"}),
        AlertInstance("ServiceUnavailable", "critical", 1.0,
                      {"service": "backend"}),   # dup
        AlertInstance("ServiceUnavailable", "critical", 1.0,
                      {"service": "twin"}),
        AlertInstance("ExcessiveLatency", "warning", 1.0,
                      {"service": "backend"}),
    ]
    deduped = dedup_alerts(alerts)
    assert len(deduped) == 3
    groups = group_alerts(deduped)
    assert "critical:ServiceUnavailable" in groups
    assert len(groups["critical:ServiceUnavailable"]) == 2
    assert "warning:ExcessiveLatency" in groups


def test_resolution_tracking_field():
    a = AlertInstance("x", "warning", 1.0, resolved=False)
    a.resolved = True
    assert a.resolved is True
