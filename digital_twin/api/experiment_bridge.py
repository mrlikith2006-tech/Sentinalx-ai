"""Bridge digital-twin benchmark/scenario results into experiment tracking.

Phase-5-owned glue only: maps twin results onto the existing
``ml_engine.training.tracking.ExperimentTracker`` contract (MLflow optional,
deterministic local JSON fallback). Never promotes models, never fabricates
runs — callers pass real result objects they produced.
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

TRACKING_EXPERIMENT = "sentinelai-x-twin-benchmarks"
TRACKING_EXPERIMENT_SCENARIOS = "sentinelai-x-twin-scenarios"


def _tracker_cls():
    """Lazily import DeepSeek's tracker; None if unavailable."""
    try:
        from ml_engine.training.tracking import ExperimentTracker
        return ExperimentTracker
    except Exception:
        return None


def log_benchmark_run(
    result: Mapping[str, Any],
    *,
    tracking_dir: str | Path,
    backend: str = "auto",
    tracking_uri: str | None = None,
) -> dict[str, Any]:
    """Log one benchmark result. ``result`` is a dict-like with at least
    ``name``, ``profile``, ``metrics`` (latency_stats etc.), ``hardware``.
    Returns a summary dict; tracking failures degrade to a warning entry,
    never raise — benchmark results must not be lost."""
    cls = _tracker_cls()
    summary: dict[str, Any] = {"experiment": TRACKING_EXPERIMENT,
                               "backend_requested": backend}
    if cls is None:
        summary["status"] = "skipped"
        summary["reason"] = "ml_engine.training.tracking unavailable"
        return summary

    run_id = f"bench-{result.get('name', 'unknown')}-{result.get('repro_hash', 'na')[:12]}"
    try:
        tracker = cls.create(
            Path(tracking_dir) / run_id,
            backend=backend,
            experiment_name=TRACKING_EXPERIMENT,
            run_id=run_id,
            tracking_uri=tracking_uri,
        )
    except Exception as exc:
        summary.update({"status": "error",
                        "reason": f"{type(exc).__name__}: {exc}"})
        return summary
    try:
        with tracker:
            tracker.log_params({
                "benchmark_name": result.get("name"),
                "profile": result.get("profile"),
                "workload": result.get("workload"),
                "concurrency": result.get("concurrency"),
                "repro_hash": result.get("repro_hash"),
            })
            metrics = dict(result.get("metrics") or {})
            # only numeric leaves are loggable as MLflow metrics
            flat = _flatten_numeric(metrics)
            if flat:
                tracker.log_metrics(flat)
            tracker.set_tags({
                "owner": "twin", "phase": "5",
                "dataset_version": str(result.get("dataset_version", "n/a")),
                "artifact_retention_days": "90",
            })
            report = result.get("report")
            if report is not None:
                p = Path(tracking_dir) / run_id / "benchmark_report.json"
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(json.dumps(report, indent=2, default=str))
                tracker.log_artifact(p, artifact_path="reports")
        summary.update({
            "status": "logged",
            "run_id": run_id,
            "backend": tracker.backend.value,
            "fallback_reason": tracker.fallback_reason,
        })
    except Exception as exc:
        summary.update({"status": "error",
                        "reason": f"{type(exc).__name__}: {exc}"})
    return summary


def log_scenario_run(
    result: Mapping[str, Any],
    *,
    tracking_dir: str | Path,
    backend: str = "auto",
    tracking_uri: str | None = None,
) -> dict[str, Any]:
    """Log one scenario-suite result (ScenarioResult / report dict)."""
    cls = _tracker_cls()
    summary: dict[str, Any] = {"experiment": TRACKING_EXPERIMENT_SCENARIOS,
                               "backend_requested": backend}
    if cls is None:
        summary["status"] = "skipped"
        summary["reason"] = "ml_engine.training.tracking unavailable"
        return summary
    suite = result.get("suite", result.get("name", "unknown"))
    run_id = f"scen-{suite}-{result.get('repro_hash', 'na')[:12]}"
    try:
        tracker = cls.create(
            Path(tracking_dir) / run_id,
            backend=backend,
            experiment_name=TRACKING_EXPERIMENT_SCENARIOS,
            run_id=run_id,
            tracking_uri=tracking_uri,
        )
    except Exception as exc:
        summary.update({"status": "error",
                        "reason": f"{type(exc).__name__}: {exc}"})
        return summary
    try:
        with tracker:
            tracker.log_params({
                "suite": suite,
                "scenario_count": result.get("scenario_count"),
                "seed": result.get("seed"),
                "repro_hash": result.get("repro_hash"),
            })
            flat = _flatten_numeric(result.get("metrics") or {})
            if flat:
                tracker.log_metrics(flat)
            tracker.set_tags({"owner": "twin", "phase": "5",
                              "artifact_retention_days": "90"})
        summary.update({"status": "logged", "run_id": run_id,
                        "backend": tracker.backend.value,
                        "fallback_reason": tracker.fallback_reason})
    except Exception as exc:
        summary.update({"status": "error",
                        "reason": f"{type(exc).__name__}: {exc}"})
    return summary


def _flatten_numeric(value: Any, prefix: str = "") -> dict[str, float]:
    out: dict[str, float] = {}
    if isinstance(value, Mapping):
        for k, v in value.items():
            out.update(_flatten_numeric(v, f"{prefix}{k}." if prefix else f"{k}."))
    elif isinstance(value, bool):
        return out
    elif isinstance(value, (int, float)):
        out[prefix.rstrip(".")] = float(value)
    return out
