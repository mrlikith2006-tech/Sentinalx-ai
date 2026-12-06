import json

from digital_twin.research_eval.evaluate import export, run_all
from digital_twin.research_eval.experiments import EXPERIMENTS


def test_registry_has_15_experiments():
    assert len(EXPERIMENTS) == 15
    ids = [e.id for e in EXPERIMENTS]
    assert ids == [f"exp{i:02d}" for i in range(1, 16)]
    kinds = {e.kind for e in EXPERIMENTS}
    assert kinds <= {"component", "mock", "integration_deferred"}


def test_every_experiment_produces_float_metrics():
    results = run_all()
    assert len(results) == 15
    for r in results:
        assert r.error is None, f"{r.id} failed: {r.error}"
        assert r.metrics, f"{r.id} produced no metrics"
        for k, v in r.metrics.items():
            assert isinstance(v, float), f"{r.id}.{k} not float: {v!r}"


def test_key_metrics_present():
    by_id = {r.id: r for r in run_all()}
    assert by_id["exp01"].metrics["task_completion_rate"] == 1.0
    assert by_id["exp02"].metrics["correct_decision_rate"] == 1.0
    assert by_id["exp02"].metrics["unauthorized_denial_rate"] == 1.0
    assert by_id["exp10"].metrics["safe_failure_behavior_rate"] > 0.9
    assert by_id["exp14"].metrics["gpu_available"] == 0.0  # CPU-only env
    assert by_id["exp14"].metrics["gpu_mean_latency_ms"] == -1.0  # sentinel
    assert by_id["exp15"].metrics["identical_hash_sequences"] == 1.0
    assert by_id["exp15"].metrics["metrics_identical"] == 1.0


def test_mock_experiments_labeled():
    mocks = {e.id for e in EXPERIMENTS if e.kind == "mock"}
    assert mocks == {"exp04", "exp06", "exp07", "exp08"}


def test_export_writes_json_and_markdown(tmp_path):
    results = run_all()
    paths = export(results, tmp_path)
    payload = json.loads(paths["json"].read_text())
    assert payload["suite"] == "sentinelai-x-phase5-research-eval"
    assert "disclaimer" in payload
    assert len(payload["experiments"]) == 15
    assert payload["kind_counts"]["component"] >= 10
    md = paths["markdown"].read_text()
    assert "exp01" in md and "exp15" in md and "mock" in md
