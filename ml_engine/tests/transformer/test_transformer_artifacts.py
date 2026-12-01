"""Hash-verified artifacts and transformer registry conflict rules."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from ml_engine.models.transformer.artifacts import (
    ArtifactError,
    save_transformer_artifact,
    verify_transformer_artifact,
)
from ml_engine.models.transformer.calibration import TemperatureCalibration
from ml_engine.models.transformer.config import default_experiment_config
from ml_engine.models.transformer.data import load_transformer_dataset
from ml_engine.models.transformer.registry import (
    TransformerModelRegistry,
    TransformerRegistryConflict,
    build_transformer_entry,
)
from ml_engine.models.transformer.uncertainty import fit_ood_thresholds


class FakeModel:
    def save_pretrained(self, path: str, safe_serialization: bool = True) -> None:
        assert safe_serialization is True
        target = Path(path)
        target.mkdir(parents=True, exist_ok=True)
        (target / "model.safetensors").write_bytes(b"fake-safe-weights")


class FakeTokenizer:
    def __init__(self) -> None:
        self.tokenizer = self

    def save_pretrained(self, path: str) -> None:
        target = Path(path)
        target.mkdir(parents=True, exist_ok=True)
        (target / "tokenizer.json").write_text("{}", encoding="utf-8")


def _build_artifact(tmp_path: Path, *, name: str = "artifact") -> tuple[Path, object]:
    config = default_experiment_config()
    dataset = load_transformer_dataset()
    candidate = config.candidates[0]
    calibration = TemperatureCalibration(
        temperature=1.25,
        status="fitted",
        n_samples=12,
        validation_log_loss_before=1.0,
        validation_log_loss_after=0.9,
    )
    ood = fit_ood_thresholds(np.zeros((12, len(dataset.classes))))
    target = tmp_path / name
    manifest = save_transformer_artifact(
        target,
        model=FakeModel(),
        tokenizer=FakeTokenizer(),
        candidate=candidate,
        classes=dataset.classes,
        model_version="0.1.0",
        experiment_id=config.experiment_id,
        experiment_config_hash=config.fingerprint(),
        dataset_reference=dataset.result.manifest.research_reference,
        training_config=config.training,
        training_summary={
            "parameters": {
                "total_parameters": 66_000_000,
                "trainable_parameters": 30_000_000,
                "tuning_mode": "partial",
            },
            "best_epoch": 2,
        },
        calibration=calibration,
        ood=ood,
        validation_metrics={"accuracy": 0.5, "f1_macro": 0.4},
        limitations=config.limitations,
        injection_threshold=0.55,
    )
    return target, manifest


def test_artifact_roundtrip_is_verified(tmp_path: Path) -> None:
    target, manifest = _build_artifact(tmp_path)
    result = verify_transformer_artifact(target)
    assert result["ok"] is True
    assert result["artifact_hash"] == manifest.artifact_hash
    assert manifest.advisory_only is True
    assert manifest.authorization_effect == "none"
    assert manifest.injection_threshold == 0.55
    assert any(
        path.suffix == ".safetensors"
        for path in (target / "checkpoint").rglob("*")
    )
    card = (target / "model_card.md").read_text(encoding="utf-8")
    assert "advisory only" in card.lower()
    assert "no authorization effect" in card.lower()


def test_artifact_detects_checksum_tampering(tmp_path: Path) -> None:
    target, _ = _build_artifact(tmp_path)
    (target / "checkpoint" / "model.safetensors").write_bytes(b"tampered")
    result = verify_transformer_artifact(target)
    assert result["ok"] is False
    assert any("checksum mismatch" in error for error in result["errors"])


def test_artifact_detects_advisory_boundary_tampering(tmp_path: Path) -> None:
    target, _ = _build_artifact(tmp_path)
    manifest_path = target / "manifest.json"
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    payload["advisory_only"] = False
    manifest_path.write_text(json.dumps(payload), encoding="utf-8")
    result = verify_transformer_artifact(target)
    assert result["ok"] is False
    assert any("advisory-only" in error for error in result["errors"])


def test_artifact_rejects_unlisted_files(tmp_path: Path) -> None:
    target, _ = _build_artifact(tmp_path)
    (target / "extra.txt").write_text("unexpected", encoding="utf-8")
    result = verify_transformer_artifact(target)
    assert result["ok"] is False
    assert any("unlisted artifact files" in error for error in result["errors"])


def test_artifact_missing_manifest(tmp_path: Path) -> None:
    with pytest.raises(ArtifactError):
        verify_transformer_artifact(tmp_path)


def test_registry_versions_and_conflicts(tmp_path: Path) -> None:
    artifact_dir, manifest = _build_artifact(tmp_path)
    registry = TransformerModelRegistry(tmp_path / "registry.json")
    entry = build_transformer_entry(
        manifest=manifest,
        artifact_path=str(artifact_dir),
        validation_metrics={"f1_macro": 0.4},
        test_metrics=None,
        compute={"train_seconds": 1.0},
        limitations=("synthetic only",),
    )
    assert registry.register(entry) == "registered"
    assert registry.find(entry.model_id, entry.model_version) is not None
    assert registry.next_version(entry.model_id) == "0.1.1"
    assert registry.register(entry) == "updated"

    conflicting = entry.model_copy(
        update={"artifact_hash": "sha256:" + "b" * 64}
    )
    with pytest.raises(TransformerRegistryConflict):
        registry.register(conflicting)
    changed_dataset = conflicting.model_copy(
        update={"dataset_content_hash": "sha256:" + "c" * 64}
    )
    with pytest.raises(TransformerRegistryConflict):
        registry.register(changed_dataset, allow_replace=True)
    summary = registry.summary()
    assert summary[0]["advisory_only"] is True
    assert summary[0]["authorization_effect"] == "none"
    reloaded = TransformerModelRegistry(tmp_path / "registry.json")
    assert len(reloaded.document.entries) == 1
