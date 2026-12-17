"""Experiment protocol, selection-lock and frozen-artifact evaluation tests."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from ml_engine.models.baseline.config import (
    ExperimentConfig,
    default_experiment_config,
)
from ml_engine.models.baseline.data import BaselineDataset
from ml_engine.models.baseline.experiment import (
    ExperimentError,
    _validate_selection_lock,
    evaluate_saved_artifact,
    run_baseline_experiment,
)


def _quick_config() -> ExperimentConfig:
    return default_experiment_config().model_copy(
        update={
            "cv_folds": 2,
            "latency_repeats": 1,
            "calibration_bins": 5,
        }
    )


def test_experiment_protocol_is_locked_and_reproducible(
    tmp_path: Path, baseline_dataset: BaselineDataset
) -> None:
    config = _quick_config()
    first = run_baseline_experiment(
        config,
        dataset=baseline_dataset,
        output_root=tmp_path / "first",
        registry_path=tmp_path / "registry.json",
        register=False,
        model_ids=["rule-keyword-tfidf", "logreg-tfidf"],
        run_name="run",
    )
    second = run_baseline_experiment(
        config,
        dataset=baseline_dataset,
        output_root=tmp_path / "second",
        registry_path=tmp_path / "registry.json",
        register=False,
        model_ids=["rule-keyword-tfidf", "logreg-tfidf"],
        run_name="run",
    )
    assert first.failures == ()
    assert second.failures == ()
    assert first.registry_errors == ()
    assert second.registry_errors == ()
    assert first.selection["selected_model_id"] == "logreg-tfidf"
    assert first.selection["selected_model_id"] == second.selection["selected_model_id"]
    assert first.selection["selection_uses_test_metrics"] is False
    assert first.selection["validation_ranking"][0]["model_id"] == (
        first.selection["selected_model_id"]
    )
    for left, right in zip(first.results, second.results, strict=True):
        assert left.spec.model_id == right.spec.model_id
        assert left.tuning.best_params == right.tuning.best_params
        assert left.validation_metrics["f1_macro"] == pytest.approx(
            right.validation_metrics["f1_macro"]
        )
        assert left.test_metrics is not None
        assert right.test_metrics is not None
        assert left.test_metrics["f1_macro"] == pytest.approx(
            right.test_metrics["f1_macro"]
        )
        assert left.artifact_manifest.artifact_hash.startswith("sha256:")
        assert (first.run_dir / "metrics" / f"{left.spec.model_id}.test.json").is_file()
        if left.spec.model_id == "logreg-tfidf":
            cv_payload = json.loads(
                (first.run_dir / "cv" / f"{left.spec.model_id}.json").read_text(
                    encoding="utf-8"
                )
            )
            fold_payload = json.loads(
                (first.run_dir / "cv" / f"{left.spec.model_id}.folds.json").read_text(
                    encoding="utf-8"
                )
            )
            assert len(cv_payload["cv_feature_fits"]) == len(fold_payload["folds"])
            for feature_fit, fold in zip(
                cv_payload["cv_feature_fits"], fold_payload["folds"], strict=True
            ):
                expected_ids = [
                    baseline_dataset.train.records[index].record_id
                    for index in fold["train_indices"]
                ]
                expected_hash = hashlib.sha256(
                    "\n".join(expected_ids).encode("utf-8")
                ).hexdigest()
                assert feature_fit["fit_record_ids_sha256"] == expected_hash
                assert feature_fit["training_records"] == len(expected_ids)
    selection_path = first.run_dir / "selection.json"
    lock_path = first.run_dir / "selection.lock"
    assert lock_path.read_text(encoding="utf-8").strip() == (
        "sha256:" + hashlib.sha256(selection_path.read_bytes()).hexdigest()
    )
    _validate_selection_lock(selection_path, lock_path)
    ranking = first.selection["validation_ranking"]
    assert all("test" not in key for item in ranking for key in item)
    assert ranking[0]["f1_macro"] >= ranking[-1]["f1_macro"]
    run_payload = json.loads(
        (first.run_dir / "run.json").read_text(encoding="utf-8")
    )
    assert run_payload["test_evaluation_policy"].startswith("Selection and calibration")
    assert len(run_payload["models"]) == 2
    assert run_payload["failures"] == []


def test_experiment_can_stop_before_test_evaluation(
    tmp_path: Path, baseline_dataset: BaselineDataset
) -> None:
    config = _quick_config()
    result = run_baseline_experiment(
        config,
        dataset=baseline_dataset,
        output_root=tmp_path / "experiments",
        registry_path=tmp_path / "registry.json",
        register=False,
        evaluate_test=False,
        model_ids=["rule-keyword-tfidf"],
        run_name="validation-only",
    )
    assert result.failures == ()
    assert result.results[0].test_metrics is None
    assert result.results[0].test_latency is None
    assert result.results[0].test_memory is None
    assert not (
        result.run_dir / "metrics" / "rule-keyword-tfidf.test.json"
    ).exists()
    assert (result.run_dir / "selection.lock").is_file()
    payload = json.loads(
        (result.run_dir / "run.json").read_text(encoding="utf-8")
    )
    assert payload["models"][0]["test_metrics"] is None


def test_selection_lock_detects_tampering(
    tmp_path: Path, baseline_dataset: BaselineDataset
) -> None:
    result = run_baseline_experiment(
        _quick_config(),
        dataset=baseline_dataset,
        output_root=tmp_path / "experiments",
        registry_path=tmp_path / "registry.json",
        register=False,
        evaluate_test=False,
        model_ids=["rule-keyword-tfidf"],
        run_name="lock-test",
    )
    selection_path = result.run_dir / "selection.json"
    lock_path = result.run_dir / "selection.lock"
    _validate_selection_lock(selection_path, lock_path)
    payload = json.loads(selection_path.read_text(encoding="utf-8"))
    payload["selected_model_id"] = "tampered"
    selection_path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    with pytest.raises(ExperimentError):
        _validate_selection_lock(selection_path, lock_path)
    selection_path.unlink()
    with pytest.raises(ExperimentError):
        _validate_selection_lock(selection_path, lock_path)


def test_frozen_artifact_evaluation_matches_recorded_test_metrics(
    tmp_path: Path, baseline_dataset: BaselineDataset
) -> None:
    result = run_baseline_experiment(
        _quick_config(),
        dataset=baseline_dataset,
        output_root=tmp_path / "experiments",
        registry_path=tmp_path / "registry.json",
        register=False,
        model_ids=["logreg-tfidf"],
        run_name="artifact-eval",
    )
    model = result.results[0]
    recorded = json.loads(
        (result.run_dir / "metrics" / "logreg-tfidf.test.json").read_text(
            encoding="utf-8"
        )
    )
    metrics = evaluate_saved_artifact(
        model.artifact_dir,
        split="test",
        dataset=baseline_dataset,
        output_dir=tmp_path / "evaluation",
        calibration_bins=5,
        latency_repeats=1,
    )
    assert metrics["f1_macro"] == pytest.approx(recorded["f1_macro"])
    assert metrics["artifact_hash"] == model.artifact_manifest.artifact_hash
    assert (tmp_path / "evaluation" / "metrics.json").is_file()
    assert (tmp_path / "evaluation" / "predictions.jsonl").is_file()
