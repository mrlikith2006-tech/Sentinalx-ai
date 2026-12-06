"""Digital twin metrics — Phase 5 owned instrumentation.

Dependency-free Prometheus text-format exporter (no prometheus_client).
Bounded labels only: service, state, benchmark — never request IDs, prompts,
PII, or org IDs at high cardinality. Org metrics use a coarse `org_count`
gauge, not per-org series.
"""
import threading
import time
from collections import defaultdict

_lock = threading.Lock()
_counters: dict[str, float] = defaultdict(float)
_histograms: dict[str, list[float]] = defaultdict(list)
_gauges: dict[str, float] = {}
_started = time.time()

# Metric name registry — instrumentation contract for the twin service.
METRICS = {
    "http_requests_total": "counter",
    "http_request_duration_seconds": "histogram",
    "twin_simulations_running": "gauge",
    "twin_simulations_total": "counter",
    "twin_events_processed_total": "counter",
    "twin_jobs_queued": "gauge",
    "twin_jobs_completed_total": "counter",
    "twin_jobs_failed_total": "counter",
    "twin_benchmark_duration_seconds": "histogram",
    "twin_resource_utilization_ratio": "gauge",
}


def inc_counter(name: str, labels: dict[str, str] | None = None, value: float = 1.0):
    key = _key(name, labels)
    with _lock:
        _counters[key] += value


def observe_histogram(name: str, value: float,
                      labels: dict[str, str] | None = None):
    key = _key(name, labels)
    with _lock:
        h = _histograms[key]
        h.append(value)
        if len(h) > 10000:           # bounded reservoir
            del h[:5000]


def set_gauge(name: str, value: float, labels: dict[str, str] | None = None):
    key = _key(name, labels)
    with _lock:
        _gauges[key] = value


def _key(name: str, labels: dict[str, str] | None) -> str:
    if not labels:
        return name
    return name + "{" + ",".join(f'{k}="{v}"' for k, v in sorted(labels.items())) + "}"


def render_prometheus() -> str:
    """Render metrics in Prometheus text exposition format."""
    lines = []
    with _lock:
        # counters
        for key, val in sorted(_counters.items()):
            name = key.split("{")[0]
            lines.append(f"# TYPE {name} counter")
            lines.append(f"{key} {val}")
        # gauges
        for key, val in sorted(_gauges.items()):
            name = key.split("{")[0]
            lines.append(f"# TYPE {name} gauge")
            lines.append(f"{key} {val}")
        # histograms: emit count/sum + fixed buckets
        buckets = [0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0]
        for key, vals in sorted(_histograms.items()):
            name = key.split("{")[0]
            base = key.split("{")[0]
            label_part = key[len(base):] if "{" in key else ""
            lines.append(f"# TYPE {name} histogram")
            for b in buckets:
                le = f'le="{b}"'
                lbl = label_part[:-1] + "," + le + "}" if label_part else f'{{{le}}}'
                count = sum(1 for v in vals if v <= b)
                lines.append(f"{name}_bucket{lbl} {count}")
            lines.append(f"{name}_bucket{{le=\"+Inf\"}} {len(vals)}")
            lines.append(f"{name}_sum {sum(vals):.6f}")
            lines.append(f"{name}_count {len(vals)}")
        lines.append(f'twin_uptime_seconds {time.time() - _started:.0f}')
    return "\n".join(lines) + "\n"


def record_http(method: str, path: str, status: int, duration_s: float):
    """Standard HTTP instrumentation — bounded labels only."""
    route = path.split("?")[0]
    # normalize IDs to avoid cardinality explosion
    parts = route.strip("/").split("/")
    norm = "/".join("{id}" if p and p[0] in "0123456789abcdef-" and len(p) > 8 else p
                    for p in parts) or "/"
    labels = {"method": method, "route": norm, "status": str(status // 100) + "xx"}
    inc_counter("http_requests_total", labels)
    inc_counter("http_requests_total", {"service": "digital_twin",
                                         "status_class": str(status // 100) + "xx"})
    observe_histogram("http_request_duration_seconds", duration_s, labels)
