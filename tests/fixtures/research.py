"""Synthetic research/reproducibility builders — sim configs, benchmarks,
experiment metadata. Shapes follow the owner research contracts; values are
fictional and explicitly labeled synthetic or fixture-recorded.
"""

from __future__ import annotations

import hashlib
import uuid

from .synthetic import SYNTHETIC_LICENSE, _default_uuid, _digest, _later, _now


def make_simulation_config(
    *,
    config_id: uuid.UUID | None = None,
    seed: int = 42,
    org_count: int = 3,
    agent_count: int = 9,
) -> dict:
    """Synthetic digital-twin simulation configuration."""
    cid = config_id or _default_uuid()
    return {
        "config_id": str(cid),
        "seed": seed,
        "scale": {"organizations": org_count, "agents": agent_count},
        "scenario_suite": "normal_operations",
        "isolation": {"default": "deny", "network": "none", "filesystem": "none"},
        "resource_limits": {"max_events": 1000, "max_duration_seconds": 60},
        "synthetic": True,
    }


def make_benchmark_result(
    *,
    benchmark_id: uuid.UUID | None = None,
    name: str = "synthetic-latency",
    samples: int = 100,
) -> dict:
    """Synthetic benchmark record — measurements are fixture values."""
    bid = benchmark_id or _default_uuid()
    seed = int(_digest(str(bid))[:8], 16)
    mean = round(1.0 + (seed % 100) / 100.0, 3)
    return {
        "benchmark_id": str(bid),
        "name": name,
        "samples": samples,
        "latency_ms": {
            "mean": mean,
            "p50": round(mean * 0.9, 3),
            "p95": round(mean * 1.5, 3),
            "p99": round(mean * 2.0, 3) if samples >= 100 else None,
        },
        "throughput_rps": round(1000.0 / mean, 2),
        "error_rate": 0.0,
        "reproducibility_hash": _digest(f"bench:{bid}:{seed}"),
        "hardware": {"cpu": "synthetic", "gpu_available": False},
        "synthetic": True,
        "license": SYNTHETIC_LICENSE,
    }


def make_experiment_metadata(
    *,
    experiment_id: uuid.UUID | None = None,
    name: str = "synthetic-ablation",
    status: str = "completed",
) -> dict:
    """Synthetic research-experiment metadata record."""
    eid = experiment_id or _default_uuid()
    return {
        "experiment_id": str(eid),
        "name": name,
        "hypothesis": "synthetic hypothesis — fixture only",
        "status": status,
        "seeds": [101, 102, 103],
        "config_hash": _digest(f"exp:{eid}"),
        "dataset_refs": ["synthetic-security-events"],
        "started_at": _now(),
        "finished_at": _later(60),
        "metrics": {"f1_macro": 0.0, "note": "placeholder — not a result"},
        "evidence": {"kind": "synthetic_fixture", "license": SYNTHETIC_LICENSE},
        "synthetic": True,
    }
