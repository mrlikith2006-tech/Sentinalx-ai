"""Hash-verified model artifacts using skops instead of executable pickle.

Artifacts contain JSON metadata plus skops-serialized sklearn components. A
loader verifies every checksum and rejects skops types outside an explicit
sklearn/NumPy/SciPy allowlist before a component is constructed.
"""
from __future__ import annotations

import hashlib
import json
import platform
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

import skops.io as sio
from pydantic import BaseModel, ConfigDict, Field

from ml_engine.models.baseline.config import (
    FeatureConfig,
    FeatureSet,
    ModelFamily,
    ModelSpec,
)
from ml_engine.models.baseline.features import FeatureBundle
from ml_engine.models.baseline.rules import RuleBasedClassifier
from ml_engine.models.baseline.training import (
    ModelPredictor,
    TemperatureCalibration,
    TuningResult,
)
from ml_engine.training.schema import DatasetReference, canonical_json

ARTIFACT_SCHEMA_VERSION = "1.0.0"
SAFE_FORMAT = "skops+json"
ALLOWED_SKOPS_PREFIXES = ("sklearn.", "numpy.", "scipy.")


class ArtifactError(ValueError):
    """An artifact is missing, corrupt, or violates the loading policy."""


class ModelArtifactManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    artifact_schema_version: str = ARTIFACT_SCHEMA_VERSION
    safe_format: str = SAFE_FORMAT
    model_id: str
    model_version: str
    family: ModelFamily
    feature_set: FeatureSet
    description: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    experiment_id: str
    experiment_config_hash: str
    dataset: DatasetReference
    classes: tuple[str, ...]
    score_kind: str
    calibration: dict[str, Any]
    hyperparameters: dict[str, Any]
    cross_validation: dict[str, Any]
    validation_metrics: dict[str, Any]
    feature_manifest: dict[str, Any]
    dependencies: dict[str, str]
    files: tuple[str, ...]
    artifact_hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    limitations: tuple[str, ...] = ()
    intended_use: str = (
        "Defensive research baseline for comparison inside SentinelAI X; not a "
        "production detector and not an authorization decision."
    )
    out_of_scope: tuple[str, ...] = (
        "Granting or denying permissions.",
        "Replacing gateway policy enforcement.",
        "Processing private conversations, credentials or confidential data.",
        "Claiming real-world detection performance from synthetic templates.",
    )

    def to_markdown(self) -> str:
        metrics = self.validation_metrics
        calibration = self.calibration
        lines = [
            f"# Model card — {self.model_id} v{self.model_version}",
            "",
            f"- Artifact schema: `{self.artifact_schema_version}`",
            f"- Safe format: `{self.safe_format}`",
            f"- Family: `{self.family.value}`",
            f"- Feature set: `{self.feature_set.value}`",
            f"- Experiment: `{self.experiment_id}`",
            f"- Config hash: `{self.experiment_config_hash}`",
            f"- Dataset: `{self.dataset.dataset_id}` v{self.dataset.version}",
            f"- Dataset content hash: `{self.dataset.content_hash}`",
            f"- Created: {self.created_at.isoformat()}",
            "",
            "## Intended use",
            "",
            self.intended_use,
            "",
            "## Out of scope",
            "",
        ]
        lines.extend(f"- {item}" for item in self.out_of_scope)
        lines.extend(
            [
                "",
                "## Feature boundary",
                "",
                f"- Feature count: {self.feature_manifest.get('n_features')}",
                f"- TF-IDF vocabulary size: {self.feature_manifest.get('tfidf_vocabulary_size')}",
                f"- Feature vocabulary hash: `{self.feature_manifest.get('vocabulary_hash')}`",
                ("- Labels, group IDs, record IDs, event timestamps, and the "
                "synthetic `event_family`/`severity` metadata fields are excluded."),
                "",
                "## Training protocol",
                "",
                "- Features and hyperparameters were fit on the training split.",
                ("- Hyperparameters were selected with group-aware cross-validation "
                "on the training split only."),
                "- Temperature calibration was fit on the validation split.",
                "- The test split was not used for feature fitting, tuning or calibration.",
                "",
                "## Hyperparameters",
                "",
                "```json",
                json.dumps(self.hyperparameters, indent=2, sort_keys=True),
                "```",
                "",
                "## Cross-validation",
                "",
                f"- Mean macro-F1: {self.cross_validation.get('cv_mean_macro_f1')}",
                f"- Standard deviation: {self.cross_validation.get('cv_std_macro_f1')}",
                f"- Candidate configurations: {self.cross_validation.get('n_candidates')}",
                f"- Folds: {self.cross_validation.get('n_splits')}",
                "",
                "## Validation metrics",
                "",
                "| Metric | Value |",
                "|---|---:|",
            ]
        )
        for key in (
            "accuracy",
            "precision_macro",
            "recall_macro",
            "f1_macro",
            "f1_weighted",
            "false_positive_rate_macro",
            "false_negative_rate_macro",
            "pr_auc_macro",
            "roc_auc_macro",
            "log_loss",
            "brier_score_multiclass",
        ):
            value = metrics.get(key)
            lines.append(f"| {key} | {_format_metric(value)} |")
        calibration_ece = metrics.get("calibration", {}).get("ece")
        classwise_ece = metrics.get("calibration", {}).get("ece_classwise_macro")
        lines.extend(
            [
                f"| calibration_ece_top_label | {_format_metric(calibration_ece)} |",
                f"| calibration_ece_classwise_macro | {_format_metric(classwise_ece)} |",
                "",
                "## Calibration",
                "",
                f"- Method: `{calibration.get('status')}`",
                f"- Temperature: {calibration.get('temperature')}",
                f"- Validation log loss before: {calibration.get('validation_log_loss_before')}",
                f"- Validation log loss after: {calibration.get('validation_log_loss_after')}",
                "",
                "## Limitations",
                "",
            ]
        )
        lines.extend(f"- {item}" for item in self.limitations)
        lines.extend(
            [
                "",
                "## Verification",
                "",
                ("Load this artifact with `ml_engine.models.baseline.serialization."
                "load_model_artifact`, which verifies all checksums and rejects "
                "unallowlisted skops types. Test metrics are recorded by the "
                "experiment run and were not used to select this model."),
                "",
            ]
        )
        return "\n".join(lines)


@dataclass(frozen=True)
class LoadedArtifact:
    directory: Path
    manifest: ModelArtifactManifest
    predictor: ModelPredictor
    artifact_hash: str


def _format_metric(value: Any) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.6f}"
    return str(value)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return "sha256:" + digest.hexdigest()


def _write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _dependencies() -> dict[str, str]:
    packages = {}
    for name in ("scikit-learn", "numpy", "scipy", "skops", "pydantic"):
        try:
            packages[name] = version(name)
        except PackageNotFoundError:  # pragma: no cover - environment dependent
            packages[name] = "not-installed"
    packages["python"] = sys.version.split()[0]
    packages["platform"] = platform.platform()
    return packages


def _allowed_skops_type(name: str) -> bool:
    return any(name.startswith(prefix) for prefix in ALLOWED_SKOPS_PREFIXES)


def _load_skops(path: Path) -> Any:
    untrusted = list(sio.get_untrusted_types(file=str(path)))
    rejected = [name for name in untrusted if not _allowed_skops_type(str(name))]
    if rejected:
        raise ArtifactError(
            "artifact contains skops types outside the allowlist: "
            + ", ".join(sorted(map(str, rejected)))
        )
    return sio.load(str(path), trusted=untrusted)


def save_model_artifact(
    directory: str | Path,
    *,
    predictor: ModelPredictor,
    spec: ModelSpec,
    model_version: str,
    experiment_id: str,
    experiment_config_hash: str,
    dataset_reference: DatasetReference,
    tuning: TuningResult,
    validation_metrics: Mapping[str, Any],
    limitations: Sequence[str],
) -> ModelArtifactManifest:
    """Write a hash-addressed, skops-based model artifact."""
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    feature_config = predictor.features.config
    _write_json(target / "feature_config.json", feature_config.model_dump(mode="json"))
    _write_json(target / "classes.json", list(predictor.classes))
    _write_json(target / "calibration.json", predictor.calibration.to_dict())

    files: list[str] = [
        "feature_config.json",
        "classes.json",
        "calibration.json",
    ]
    if predictor.features.vectorizer is not None:
        sio.dump(predictor.features.vectorizer, str(target / "vectorizer.skops"))
        files.append("vectorizer.skops")
    if predictor.features.scaler is not None:
        sio.dump(predictor.features.scaler, str(target / "scaler.skops"))
        files.append("scaler.skops")
    if isinstance(predictor.estimator, RuleBasedClassifier):
        _write_json(target / "rules.json", predictor.estimator.to_dict())
        files.append("rules.json")
    else:
        sio.dump(predictor.estimator, str(target / "estimator.skops"))
        files.append("estimator.skops")

    # Build one provisional manifest so the card and the final manifest share
    # the same timestamp and every manifest field is covered by the artifact
    # hash. The hash covers both manifest.json and checksums.json.
    files.append("model_card.md")
    provisional = ModelArtifactManifest(
        artifact_schema_version=ARTIFACT_SCHEMA_VERSION,
        safe_format=SAFE_FORMAT,
        model_id=spec.model_id,
        model_version=model_version,
        family=spec.family,
        feature_set=spec.feature_set,
        description=spec.description,
        created_at=datetime.now(UTC),
        experiment_id=experiment_id,
        experiment_config_hash=experiment_config_hash,
        dataset=dataset_reference,
        classes=tuple(predictor.classes),
        score_kind=predictor.score_kind,
        calibration=predictor.calibration.to_dict(),
        hyperparameters=tuning.best_params,
        cross_validation={
            "cv_mean_macro_f1": tuning.cv_mean,
            "cv_std_macro_f1": tuning.cv_std,
            "cv_scores": list(tuning.cv_scores),
            "n_candidates": tuning.n_candidates,
            "n_splits": tuning.n_splits,
            "weighting_applied": tuning.weighting_applied,
            "warnings": list(tuning.warnings),
        },
        validation_metrics=dict(validation_metrics),
        feature_manifest=predictor.features.manifest(),
        dependencies=_dependencies(),
        files=tuple(files),
        limitations=tuple(limitations),
        artifact_hash="sha256:" + "0" * 64,
    )
    (target / "model_card.md").write_text(provisional.to_markdown(), encoding="utf-8")

    checksums = {name: _sha256_file(target / name) for name in sorted(files)}
    _write_json(target / "checksums.json", checksums)
    manifest_payload = provisional.model_dump(mode="json", exclude={"artifact_hash"})
    artifact_hash = "sha256:" + hashlib.sha256(
        canonical_json({"manifest": manifest_payload, "checksums": checksums})
    ).hexdigest()
    manifest = provisional.model_copy(update={"artifact_hash": artifact_hash})
    _write_json(target / "manifest.json", manifest.model_dump(mode="json"))
    return manifest


def verify_artifact(directory: str | Path) -> dict[str, Any]:
    """Verify checksums, file coverage and the artifact-level hash."""
    target = Path(directory)
    manifest_path = target / "manifest.json"
    checksums_path = target / "checksums.json"
    if not manifest_path.is_file():
        raise ArtifactError(f"manifest not found: {manifest_path}")
    if not checksums_path.is_file():
        raise ArtifactError(f"checksums not found: {checksums_path}")
    try:
        manifest = ModelArtifactManifest.model_validate_json(
            manifest_path.read_text(encoding="utf-8")
        )
    except Exception as exc:
        raise ArtifactError(f"invalid artifact manifest: {exc}") from exc
    checksums = json.loads(checksums_path.read_text(encoding="utf-8"))
    if not isinstance(checksums, dict):
        raise ArtifactError("checksums.json must contain an object")
    errors: list[str] = []
    if set(manifest.files) != set(checksums):
        errors.append("manifest file list does not match checksums")
    for name, expected in sorted(checksums.items()):
        if not isinstance(name, str) or Path(name).name != name:
            errors.append("checksum entry has an unsafe file name")
            continue
        if not isinstance(expected, str) or not re.fullmatch(
            r"sha256:[0-9a-f]{64}", expected
        ):
            errors.append(f"invalid checksum value: {name}")
            continue
        path = target / name
        if not path.is_file():
            errors.append(f"missing file: {name}")
            continue
        actual = _sha256_file(path)
        if actual != expected:
            errors.append(f"checksum mismatch: {name}")
    allowed_files = set(checksums) | {"manifest.json", "checksums.json"}
    actual_files = {path.name for path in target.iterdir() if path.is_file()}
    extras = sorted(actual_files - allowed_files)
    if extras:
        errors.append("unlisted artifact files: " + ", ".join(extras))
    manifest_payload = manifest.model_dump(mode="json", exclude={"artifact_hash"})
    expected_hash = "sha256:" + hashlib.sha256(
        canonical_json({"manifest": manifest_payload, "checksums": checksums})
    ).hexdigest()
    if manifest.artifact_hash != expected_hash:
        errors.append("artifact hash does not match manifest and checksums")
    return {
        "ok": not errors,
        "errors": tuple(errors),
        "manifest": manifest,
        "artifact_hash": expected_hash,
    }


def load_model_artifact(directory: str | Path) -> LoadedArtifact:
    """Verify and load an artifact under the restricted skops type policy."""
    target = Path(directory)
    verification = verify_artifact(target)
    if not verification["ok"]:
        raise ArtifactError(
            "artifact verification failed: " + "; ".join(verification["errors"])
        )
    manifest: ModelArtifactManifest = verification["manifest"]
    feature_config = FeatureConfig.model_validate_json(
        (target / "feature_config.json").read_text(encoding="utf-8")
    )
    classes = tuple(
        json.loads((target / "classes.json").read_text(encoding="utf-8"))
    )
    if classes != manifest.classes:
        raise ArtifactError("classes.json does not match the manifest")
    if (
        manifest.feature_manifest.get("feature_config")
        != feature_config.model_dump(mode="json")
    ):
        raise ArtifactError("feature_config.json does not match the manifest")
    calibration_payload = json.loads(
        (target / "calibration.json").read_text(encoding="utf-8")
    )
    if calibration_payload != manifest.calibration:
        raise ArtifactError("calibration.json does not match the manifest")
    calibration = TemperatureCalibration.from_dict(calibration_payload)
    vectorizer = (
        _load_skops(target / "vectorizer.skops")
        if (target / "vectorizer.skops").is_file()
        else None
    )
    scaler = (
        _load_skops(target / "scaler.skops")
        if (target / "scaler.skops").is_file()
        else None
    )
    features = FeatureBundle.from_components(
        feature_set=manifest.feature_set,
        config=feature_config,
        vectorizer=vectorizer,
        scaler=scaler,
    )
    if manifest.family is ModelFamily.RULE_BASED:
        rules_path = target / "rules.json"
        if not rules_path.is_file():
            raise ArtifactError("rule artifact is missing rules.json")
        estimator = RuleBasedClassifier.from_dict(
            json.loads(rules_path.read_text(encoding="utf-8"))
        )
        estimator.classes_ = classes
    else:
        estimator_path = target / "estimator.skops"
        if not estimator_path.is_file():
            raise ArtifactError("model artifact is missing estimator.skops")
        estimator = _load_skops(estimator_path)
    estimator_classes = tuple(
        str(item) for item in getattr(estimator, "classes_", ())
    )
    if estimator_classes and estimator_classes != classes:
        raise ArtifactError("estimator classes do not match the manifest")
    predictor = ModelPredictor(
        estimator=estimator,
        classes=classes,
        score_kind=manifest.score_kind,
        features=features,
        calibration=calibration,
    )
    return LoadedArtifact(
        directory=target,
        manifest=manifest,
        predictor=predictor,
        artifact_hash=manifest.artifact_hash,
    )


def artifact_reference(directory: str | Path, *, root: str | Path) -> str:
    target = Path(directory).resolve()
    root_path = Path(root).resolve()
    try:
        return target.relative_to(root_path).as_posix()
    except ValueError:
        return target.as_posix()
