"""Training pipeline, tracking, checkpoint, tuning and evaluation tests."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from ml_engine.models.baseline.config import default_experiment_config
from ml_engine.models.baseline.data import BaselineDataset, make_group_folds
from ml_engine.models.baseline.experiment import (
    ExperimentError,
    run_baseline_experiment,
)
from ml_engine.models.baseline.features import build_feature_bundle
from ml_engine.training import preprocessing as preprocessing_cli
from ml_engine.training import train as train_cli
from ml_engine.training.checkpointing import CheckpointError, CheckpointStore
from ml_engine.training.evaluate import evaluate_run
from ml_engine.training.optimization import PatienceEarlyStopping, optimize_model
from ml_engine.training.pipeline import PipelineResult, TrainingPipeline
from ml_engine.training.profiles import (
    Device,
    EarlyStoppingConfig,
    ProfileError,
    ResourceConfig,
    TrackingBackend,
    TrackingConfig,
    TrainingProfile,
    TuningConfig,
    TuningStrategy,
    default_training_profiles,
    get_training_profile,
    load_training_profile,
    load_training_profiles,
    write_training_profiles,
)
from ml_engine.training.schema import PreprocessingConfig
from ml_engine.training.tracking import (
    ExperimentTracker,
    TrackingError,
    flatten_mapping,
)


def test_default_profiles_are_stable_and_round_trip(tmp_path: Path) -> None:
    profiles = default_training_profiles()
    assert set(profiles) == {"cpu_dev", "gpu_standard", "research_extended"}

    cpu_dev = profiles["cpu_dev"]
    standard = profiles["gpu_standard"]
    research = profiles["research_extended"]
    assert cpu_dev.evaluate_test is False
    assert cpu_dev.register_models is False
    assert cpu_dev.resource.device is Device.CPU
    assert standard.evaluate_test is True
    assert standard.register_models is True
    assert standard.cv_folds == 4
    assert research.register_models is False
    assert research.cv_folds == 5
    assert research.tuning.strategy is TuningStrategy.AUTO

    # Fingerprints are deterministic across repeated construction.
    assert cpu_dev.fingerprint() == (
        default_training_profiles()["cpu_dev"].fingerprint()
    )

    path = tmp_path / "profiles.json"
    write_training_profiles(profiles, path)
    loaded = load_training_profiles(path)
    assert {
        name: profile.fingerprint() for name, profile in loaded.items()
    } == {
        name: profile.fingerprint() for name, profile in profiles.items()
    }
    assert load_training_profile("cpu_dev", path=path).name == "cpu_dev"

    with pytest.raises(ProfileError):
        get_training_profile("missing-profile")
    with pytest.raises(ProfileError):
        load_training_profile("missing-profile", path=path)


def test_profile_validation_rejects_inconsistent_contracts() -> None:
    with pytest.raises(ValidationError):
        TrainingProfile(
            name="bad-tuning",
            description="optuna without trials",
            tuning=TuningConfig(strategy=TuningStrategy.OPTUNA, n_trials=0),
        )
    with pytest.raises(ValidationError):
        TrainingProfile(
            name="bad-resource",
            description="GPU required on CPU device",
            resource=ResourceConfig(device=Device.CPU, require_gpu=True),
        )


def test_flatten_mapping_produces_stable_dotted_keys() -> None:
    flattened = flatten_mapping(
        {"model": {"f1": 0.5, "tags": ["a", "b"]}, "seed": 42}
    )
    assert flattened["model.f1"] == 0.5
    assert flattened["seed"] == 42
    assert json.loads(flattened["model.tags"]) == ["a", "b"]


def test_local_tracker_records_params_metrics_and_artifacts(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "tracking"
    tracker = ExperimentTracker.create(
        directory,
        backend=TrackingBackend.LOCAL,
        experiment_name="unit-test",
        run_id="run-1",
    )
    artifact = tmp_path / "artifact.txt"
    artifact.write_text("payload", encoding="utf-8")
    tracker.start(
        params={"nested": {"value": 3}, "seed": 42},
        tags={"kind": "unit"},
    )
    tracker.log_metrics({"f1": 0.5, "count": 2, "ignored": None})
    tracker.log_artifact(artifact)
    tracker.end()

    payload = json.loads((directory / "run.json").read_text(encoding="utf-8"))
    assert payload["backend"] == "local"
    assert payload["status"] == "FINISHED"
    assert payload["params"]["nested.value"] == 3
    assert payload["params"]["seed"] == 42
    assert payload["tags"]["kind"] == "unit"

    metrics = [
        json.loads(line)
        for line in (directory / "metrics.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line
    ]
    assert metrics[0]["metrics"] == {"f1": 0.5, "count": 2.0}

    artifacts = [
        json.loads(line)
        for line in (directory / "artifacts.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line
    ]
    assert artifacts[0]["sha256"].startswith("sha256:")
    assert artifacts[0]["size_bytes"] == len("payload")


def test_auto_tracking_falls_back_to_local(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import ml_engine.training.tracking as tracking_module

    monkeypatch.setattr(tracking_module, "_mlflow_available", lambda: False)
    tracker = ExperimentTracker.create(
        tmp_path / "auto",
        backend=TrackingBackend.AUTO,
        run_id="run-auto",
    )
    assert tracker.backend is TrackingBackend.LOCAL
    assert tracker.fallback_reason is not None
    assert "mlflow" in tracker.fallback_reason

    with pytest.raises(TrackingError):
        ExperimentTracker.create(
            tmp_path / "required",
            backend=TrackingBackend.MLFLOW,
            run_id="run-required",
        )


def test_checkpoint_round_trip_and_compatibility(
    tmp_path: Path, baseline_dataset: BaselineDataset
) -> None:
    profile = get_training_profile("cpu_dev")
    config = default_experiment_config()
    run_dir = tmp_path / "run"
    store = CheckpointStore.create(
        run_dir,
        profile=profile,
        config=config,
        dataset=baseline_dataset,
        run_id="run-1",
    )
    store.mark_model_started("rule-keyword-tfidf")
    store.mark_model_completed(
        "rule-keyword-tfidf",
        {"validation_f1_macro": 0.5},
        artifact_hash="sha256:" + "a" * 64,
    )

    checkpoint = run_dir / "checkpoints" / "checkpoint.json"
    loaded = CheckpointStore.load(checkpoint)
    assert loaded.state.completed_ids() == ("rule-keyword-tfidf",)
    assert loaded.state.artifacts["rule-keyword-tfidf"].endswith("a" * 64)
    assert loaded.state.status == "running"

    loaded.require_compatible(
        profile=profile, config=config, dataset=baseline_dataset
    )
    with pytest.raises(CheckpointError):
        loaded.require_compatible(
            profile=profile,
            config=config.model_copy(update={"seed": config.seed + 1}),
            dataset=baseline_dataset,
        )

    loaded.mark_completed({"selected_model_id": "rule-keyword-tfidf"})
    assert CheckpointStore.load(checkpoint).state.status == "completed"

    checkpoint.write_text("{not json", encoding="utf-8")
    with pytest.raises(CheckpointError):
        CheckpointStore.load(checkpoint)


def test_failing_completion_hook_aborts_without_model_failure(
    tmp_path: Path, baseline_dataset: BaselineDataset
) -> None:
    config = default_experiment_config().model_copy(
        update={"cv_folds": 2, "latency_repeats": 1, "calibration_bins": 5}
    )

    def fail(_result: object) -> None:
        raise RuntimeError("checkpoint write failed")

    with pytest.raises(ExperimentError):
        run_baseline_experiment(
            config,
            dataset=baseline_dataset,
            output_root=tmp_path / "hook",
            registry_path=tmp_path / "registry.json",
            evaluate_test=False,
            register=False,
            model_ids=["rule-keyword-tfidf"],
            on_model_complete=fail,
        )
    assert list((tmp_path / "hook").glob("*/failures/*.json")) == []


def test_patience_early_stopping_tracks_improvement() -> None:
    stopping = PatienceEarlyStopping(
        EarlyStoppingConfig(enabled=True, patience=3, min_delta=0.01)
    )
    assert stopping.update(0.5) is False
    assert stopping.update(0.4) is False
    assert stopping.update(0.39) is False
    assert stopping.update(0.3) is True
    assert stopping.stopped is True
    assert stopping.best_value == 0.5
    assert stopping.stale == 3


def test_optimization_is_deterministic_on_training_split(
    baseline_dataset: BaselineDataset,
) -> None:
    config = default_experiment_config()
    spec = next(
        item
        for item in config.selected_models()
        if item.model_id == "logreg-tfidf"
    )
    features = build_feature_bundle(
        spec.feature_set,
        spec.feature_config(config.features),
        baseline_dataset.train.records,
    )
    folds = make_group_folds(
        baseline_dataset.train.labels,
        baseline_dataset.train.groups,
        max_splits=2,
        seed=config.seed,
    )
    tuning = TuningConfig(strategy=TuningStrategy.GRID)
    first = optimize_model(
        features,
        baseline_dataset.train.records,
        baseline_dataset.train.labels,
        folds,
        spec,
        tuning=tuning,
        seed=config.seed,
    )
    second = optimize_model(
        features,
        baseline_dataset.train.records,
        baseline_dataset.train.labels,
        folds,
        spec,
        tuning=tuning,
        seed=config.seed,
    )
    assert first.best_params == second.best_params
    assert first.cv_scores == second.cv_scores
    assert first.n_splits == 2
    assert first.backend == "sklearn_grid_search"
    assert first.cv_feature_fits == second.cv_feature_fits
    assert len(first.cv_feature_fits) == first.n_splits


@pytest.fixture(scope="module")
def pipeline_run(
    tmp_path_factory: pytest.TempPathFactory,
) -> tuple[Path, PipelineResult]:
    root = tmp_path_factory.mktemp("training-pipeline")
    profile = get_training_profile("cpu_dev").model_copy(
        update={
            "model_ids": ("rule-keyword-tfidf",),
            "early_stopping": EarlyStoppingConfig(enabled=False),
            "evaluate_test": True,
            "register_models": False,
            "tracking": TrackingConfig(backend=TrackingBackend.LOCAL),
        }
    )
    result = TrainingPipeline(
        profile=profile,
        output_root=root / "runs",
        registry_path=root / "registry.json",
        run_id="unit-run",
    ).run()
    return root, result


def test_pipeline_records_reproducible_metadata(
    pipeline_run: tuple[Path, PipelineResult],
) -> None:
    _, result = pipeline_run
    assert result.experiment is not None
    assert result.incomplete is False
    assert result.checkpoint_path is not None
    assert result.checkpoint_path.is_file()
    assert result.metadata_path is not None
    assert result.report_path is not None

    metadata = json.loads(result.metadata_path.read_text(encoding="utf-8"))
    assert metadata["profile"]["name"] == "cpu_dev"
    assert metadata["dataset_version"]["dataset_version"] == "1.0.0"
    assert metadata["seeds"]["experiment"] == 42
    assert metadata["hardware"]["device_used"] == "cpu"
    assert metadata["test_isolation"]["selection_lock_valid"] is True
    assert metadata["test_isolation"]["selection_uses_test_metrics"] is False
    assert metadata["tracking"]["backend"] == "local"
    assert metadata["incomplete"] is False
    assert metadata["architecture"][0]["artifact_hash"].startswith("sha256:")
    assert metadata["known_limitations"]

    report = result.report_path.read_text(encoding="utf-8")
    assert "Training report" in report
    assert "Test isolation" in report
    assert "Known limitations" in report

    state = json.loads(result.checkpoint_path.read_text(encoding="utf-8"))
    assert state["status"] == "completed"
    assert state["completed_models"] == ["rule-keyword-tfidf"]


def test_pipeline_resume_reuses_completed_artifacts(
    pipeline_run: tuple[Path, PipelineResult],
) -> None:
    root, first = pipeline_run
    second = TrainingPipeline(
        profile=first.profile,
        output_root=root / "runs",
        registry_path=root / "registry.json",
        run_id="unit-run",
        resume=True,
    ).run()
    assert second.resumed is True
    assert second.experiment is not None
    assert [item.spec.model_id for item in second.experiment.results] == [
        "rule-keyword-tfidf"
    ]
    metadata = json.loads(second.metadata_path.read_text(encoding="utf-8"))
    assert metadata["resumed"] is True
    assert metadata["resumed_model_ids"] == ["rule-keyword-tfidf"]


def test_evaluate_run_writes_summary_and_report(
    pipeline_run: tuple[Path, PipelineResult],
) -> None:
    _, result = pipeline_run
    summary = evaluate_run(
        result.run_dir,
        split="test",
        selected_only=True,
        latency_repeats=1,
        calibration_bins=3,
    )
    assert summary["selection_lock_valid"] is True
    assert set(summary["models"]) == {summary["selected_model_id"]}
    summary_path = Path(summary["summary_path"])
    report_path = Path(summary["report_path"])
    assert summary_path.is_file()
    assert report_path.is_file()

    payload = json.loads(summary_path.read_text(encoding="utf-8"))
    assert payload["test_isolation"]["retrained"] is False
    assert payload["test_isolation"]["tuned"] is False
    assert "Evaluation report" in report_path.read_text(encoding="utf-8")


def test_cli_lists_profiles_and_supports_dry_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert train_cli.main(["--list-profiles"]) == 0
    listing = json.loads(capsys.readouterr().out)
    assert listing["ok"] is True
    assert "cpu_dev" in listing["profiles"]

    output = tmp_path / "dry-run"
    assert (
        train_cli.main(
            [
                "--profile",
                "cpu_dev",
                "--dry-run",
                "--output",
                str(output),
            ]
        )
        == 0
    )
    plan = json.loads(capsys.readouterr().out)
    assert plan["ok"] is True
    assert plan["dry_run"] is True
    assert plan["plan"]["models"] == [
        "rule-keyword-tfidf",
        "logreg-tfidf",
        "nb-tfidf",
    ]
    assert not output.exists()

    assert train_cli.main(["--profile", "missing", "--dry-run"]) == 1


def test_preprocessing_cli_honours_config_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = PreprocessingConfig(dataset_version="9.9.9", seed=11)
    config_path = tmp_path / "preprocessing.json"
    config_path.write_text(
        json.dumps(config.model_dump(mode="json")), encoding="utf-8"
    )
    output = tmp_path / "bundle"
    assert (
        preprocessing_cli.main(
            [
                "--source",
                "synthetic",
                "--config",
                str(config_path),
                "--output",
                str(output),
            ]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["dataset_version"]["dataset_version"] == "9.9.9"
    assert payload["dataset_version"]["seed"] == 11
    assert payload["leakage_clean"] is True
    assert (output / "manifest.json").is_file()
