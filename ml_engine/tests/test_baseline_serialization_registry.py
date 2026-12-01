"""Hash-verified artifact and local model-registry tests."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from ml_engine.models.baseline.config import ExperimentConfig
from ml_engine.models.baseline.data import (
    BaselineDataset,
    make_group_folds,
)
from ml_engine.models.baseline.features import build_feature_bundle
from ml_engine.models.baseline.metrics import classification_metrics
from ml_engine.models.baseline.registry import (
    ModelRegistry,
    RegistryConflict,
    RegistryError,
    build_entry,
)
from ml_engine.models.baseline.serialization import (
    ArtifactError,
    load_model_artifact,
    save_model_artifact,
    verify_artifact,
)
from ml_engine.models.baseline.training import (
    make_predictor,
    tune_model,
)


@pytest.fixture(scope="module")
def trained_logreg(
    baseline_dataset: BaselineDataset,
    baseline_experiment_config: ExperimentConfig,
):
    dataset = baseline_dataset
    config = baseline_experiment_config
    spec = next(
        item for item in config.models if item.model_id == "logreg-tfidf"
    )
    features = build_feature_bundle(
        spec.feature_set,
        spec.feature_config(config.features),
        dataset.train.records,
    )
    folds = make_group_folds(
        dataset.train.labels, dataset.train.groups, max_splits=2, seed=42
    )
    tuning = tune_model(
        features,
        dataset.train.records,
        dataset.train.labels,
        folds,
        spec,
    )
    classes = tuple(sorted(set(dataset.train.labels)))
    predictor = make_predictor(
        tuning=tuning, spec=spec, features=features, classes=classes
    )
    predictor.fit_calibration(
        dataset.validation.records,
        dataset.validation.labels,
        method=spec.calibration,
    )
    metrics = classification_metrics(
        dataset.validation.labels,
        predictor.predict(dataset.validation.records),
        predictor.predict_proba(dataset.validation.records),
        classes,
    )
    return spec, tuning, predictor, metrics


def _save_artifact(
    target: Path,
    trained,
    dataset: BaselineDataset,
    config: ExperimentConfig,
):
    spec, tuning, predictor, metrics = trained
    return save_model_artifact(
        target,
        predictor=predictor,
        spec=spec,
        model_version="0.1.0",
        experiment_id=config.experiment_id,
        experiment_config_hash=config.fingerprint(),
        dataset_reference=dataset.result.manifest.research_reference,
        tuning=tuning,
        validation_metrics=metrics,
        limitations=config.limitations,
    )


def test_artifact_roundtrip_preserves_predictions(
    tmp_path: Path,
    trained_logreg,
    baseline_dataset: BaselineDataset,
    baseline_experiment_config: ExperimentConfig,
) -> None:
    target = tmp_path / "model"
    manifest = _save_artifact(
        target, trained_logreg, baseline_dataset, baseline_experiment_config
    )
    verification = verify_artifact(target)
    assert verification["ok"] is True
    assert verification["errors"] == ()
    loaded = load_model_artifact(target)
    assert loaded.manifest.model_id == "logreg-tfidf"
    assert loaded.manifest.artifact_hash == verification["artifact_hash"]
    assert loaded.manifest.created_at == manifest.created_at
    assert loaded.manifest.classes == manifest.classes
    original = trained_logreg[2]
    assert np.allclose(
        original.predict_proba(baseline_dataset.validation.records),
        loaded.predictor.predict_proba(baseline_dataset.validation.records),
    )
    assert (
        loaded.predictor.predict(baseline_dataset.validation.records).tolist()
        == original.predict(baseline_dataset.validation.records).tolist()
    )
    card = (target / "model_card.md").read_text(encoding="utf-8")
    assert manifest.created_at.isoformat() in card
    assert "not a production detector" in card


def test_tampered_data_file_is_rejected(
    tmp_path: Path,
    trained_logreg,
    baseline_dataset: BaselineDataset,
    baseline_experiment_config: ExperimentConfig,
) -> None:
    target = tmp_path / "model"
    _save_artifact(
        target, trained_logreg, baseline_dataset, baseline_experiment_config
    )
    classes_path = target / "classes.json"
    payload = json.loads(classes_path.read_text(encoding="utf-8"))
    payload[-1] = "TAMPERED"
    classes_path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    verification = verify_artifact(target)
    assert verification["ok"] is False
    assert any("checksum mismatch: classes.json" in item for item in verification["errors"])
    with pytest.raises(ArtifactError):
        load_model_artifact(target)


def test_tampered_manifest_is_rejected(
    tmp_path: Path,
    trained_logreg,
    baseline_dataset: BaselineDataset,
    baseline_experiment_config: ExperimentConfig,
) -> None:
    target = tmp_path / "model"
    _save_artifact(
        target, trained_logreg, baseline_dataset, baseline_experiment_config
    )
    manifest_path = target / "manifest.json"
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    payload["model_version"] = "9.9.9"
    manifest_path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    verification = verify_artifact(target)
    assert verification["ok"] is False
    assert any(
        "artifact hash does not match" in item for item in verification["errors"]
    )
    with pytest.raises(ArtifactError):
        load_model_artifact(target)


def test_manifest_file_list_and_extra_files_are_checked(
    tmp_path: Path,
    trained_logreg,
    baseline_dataset: BaselineDataset,
    baseline_experiment_config: ExperimentConfig,
) -> None:
    target = tmp_path / "model"
    _save_artifact(
        target, trained_logreg, baseline_dataset, baseline_experiment_config
    )
    manifest_path = target / "manifest.json"
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    payload["files"] = payload["files"][:-1]
    manifest_path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    verification = verify_artifact(target)
    assert verification["ok"] is False
    assert any(
        "manifest file list does not match checksums" in item
        for item in verification["errors"]
    )

    target_extra = tmp_path / "model-extra"
    _save_artifact(
        target_extra, trained_logreg, baseline_dataset, baseline_experiment_config
    )
    (target_extra / "notes.txt").write_text("unexpected\n", encoding="utf-8")
    verification = verify_artifact(target_extra)
    assert verification["ok"] is False
    assert any(
        "unlisted artifact files: notes.txt" in item
        for item in verification["errors"]
    )


def test_registry_versions_and_conflicts(
    tmp_path: Path,
    trained_logreg,
    baseline_dataset: BaselineDataset,
    baseline_experiment_config: ExperimentConfig,
) -> None:
    target = tmp_path / "model"
    manifest = _save_artifact(
        target, trained_logreg, baseline_dataset, baseline_experiment_config
    )
    registry = ModelRegistry(tmp_path / "registry.json")
    assert registry.next_version("logreg-tfidf") == "0.1.0"
    entry = build_entry(
        manifest=manifest,
        artifact_path="model",
        validation_metrics=manifest.validation_metrics,
        test_metrics=None,
        limitations=manifest.limitations,
    )
    assert registry.register(entry) == "registered"
    assert registry.next_version("logreg-tfidf") == "0.1.1"
    assert registry.find("logreg-tfidf").artifact_hash == manifest.artifact_hash
    assert registry.register(entry) == "updated"
    conflicting = entry.model_copy(
        update={"artifact_hash": "sha256:" + "1" * 64}
    )
    with pytest.raises(RegistryConflict):
        registry.register(conflicting)
    changed_provenance = conflicting.model_copy(
        update={"dataset_content_hash": "sha256:" + "2" * 64}
    )
    with pytest.raises(RegistryConflict):
        registry.register(changed_provenance, allow_replace=True)
    replacement = entry.model_copy(
        update={
            "artifact_hash": "sha256:" + "3" * 64,
            "notes": "explicit replacement",
        }
    )
    assert registry.register(replacement, allow_replace=True) == "replaced"
    assert registry.find("logreg-tfidf").artifact_hash == "sha256:" + "3" * 64


def test_invalid_registry_file_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "registry.json"
    path.write_text("{not json\n", encoding="utf-8")
    with pytest.raises(RegistryError):
        ModelRegistry(path)
