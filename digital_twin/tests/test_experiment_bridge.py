import json

from digital_twin.api.experiment_bridge import (
    TRACKING_EXPERIMENT,
    log_benchmark_run,
    log_scenario_run,
)


def _bench_result(tmp_path):
    return {
        "name": "latency-lightweight",
        "profile": "lightweight",
        "workload": "noop",
        "concurrency": 1,
        "repro_hash": "abc123def4567890",
        "metrics": {"latency": {"mean": 0.001, "p95": 0.002},
                    "error_rate": 0.0, "throughput": 950.0},
        "report": {"summary": "synthetic"},
    }


def test_log_benchmark_run_local_fallback(tmp_path):
    summary = log_benchmark_run(_bench_result(tmp_path),
                                tracking_dir=tmp_path / "runs",
                                backend="local")
    assert summary["status"] == "logged"
    assert summary["experiment"] == TRACKING_EXPERIMENT
    run_dir = tmp_path / "runs" / summary["run_id"]
    run_json = json.loads((run_dir / "run.json").read_text())
    assert run_json["experiment_name"] == TRACKING_EXPERIMENT
    assert run_json["params"]["benchmark_name"] == "latency-lightweight"
    assert "benchmark_report" in (run_dir / "artifacts.jsonl").read_text()


def test_log_scenario_run(tmp_path):
    summary = log_scenario_run(
        {"suite": "normal_ops", "scenario_count": 15, "seed": 7,
         "repro_hash": "ffff00001111",
         "metrics": {"pass_rate": 1.0, "mean_latency_ms": 3.2}},
        tracking_dir=tmp_path / "runs", backend="local")
    assert summary["status"] == "logged"
    run_dir = tmp_path / "runs" / summary["run_id"]
    params = json.loads((run_dir / "params.json").read_text())
    assert params["suite"] == "normal_ops"
    metrics_lines = (run_dir / "metrics.jsonl").read_text().strip().splitlines()
    assert len(metrics_lines) == 1


def test_metrics_flatten_numeric_only(tmp_path):
    summary = log_benchmark_run(
        {**_bench_result(tmp_path),
         "metrics": {"good": 1.5, "nested": {"x": 2}, "bad": "text"}},
        tracking_dir=tmp_path / "runs", backend="local")
    assert summary["status"] == "logged"
    rec = json.loads((tmp_path / "runs" / summary["run_id"]
                      / "metrics.jsonl").read_text().strip())
    assert rec["metrics"] == {"good": 1.5, "nested.x": 2.0}


def test_tracking_failure_never_raises(tmp_path):
    # backend="mlflow" with mlflow absent -> tracker raises TrackingError;
    # bridge must degrade, not propagate
    summary = log_benchmark_run(_bench_result(tmp_path),
                                tracking_dir=tmp_path / "runs",
                                backend="mlflow")
    assert summary["status"] in {"error", "skipped", "logged"}
