"""Hash-verified transformer artifacts and checkpoint loading."""
from __future__ import annotations

import hashlib
import json
import platform
import re
import shutil
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from ml_engine.models.transformer.calibration import TemperatureCalibration
from ml_engine.models.transformer.config import ModelCandidate, TrainingConfig
from ml_engine.models.transformer.dependencies import (
    require_peft,
    require_transformer_runtime,
)
from ml_engine.models.transformer.modeling import (
    predict_logits,
    predict_logits_mc_dropout,
)
from ml_engine.models.transformer.tokenization import TokenizerPipeline
from ml_engine.models.transformer.uncertainty import OODThresholds
from ml_engine.training.schema import DatasetReference, canonical_json

ARTIFACT_SCHEMA_VERSION = "1.0.0"
SAFE_FORMAT = "safetensors+json"
ADVISORY_EFFECT = "none"


class ArtifactError(ValueError):
    """A transformer artifact is missing, corrupt or unsafe."""


class TransformerArtifactManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    artifact_schema_version: str = ARTIFACT_SCHEMA_VERSION
    safe_format: str = SAFE_FORMAT
    model_id: str
    model_version: str
    base_model_id: str
    base_model_revision: str | None = None
    architecture: str
    license_id: str
    parameters_millions: float
    total_parameters: int = Field(ge=1)
    trainable_parameters: int = Field(ge=1)
    tuning_mode: str
    classes: tuple[str, ...]
    dataset: DatasetReference
    experiment_id: str
    experiment_config_hash: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    training_config: dict[str, Any]
    calibration: dict[str, Any]
    ood: dict[str, Any]
    injection_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    injection_threshold_source: str = "fixed_0.5"
    validation_metrics: dict[str, Any]
    training_summary: dict[str, Any]
    environment: dict[str, str]
    files: tuple[str, ...]
    artifact_hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    advisory_only: bool = True
    authorization_effect: str = ADVISORY_EFFECT
    intended_use: str = (
        "Experimental defensive classification and review-triage signal inside "
        "SentinelAI X. It is not an authorization decision."
    )
    out_of_scope: tuple[str, ...] = (
        "Granting or denying permissions.",
        "Replacing gateway policy enforcement or human approval.",
        "Claiming real-world detection performance from synthetic templates.",
        "Processing private conversations, credentials or confidential data.",
        "Autonomous blocking, quarantine or escalation without review.",
    )
    limitations: tuple[str, ...] = ()

    def to_markdown(self) -> str:
        metrics = self.validation_metrics
        lines = [
            f"# Transformer model card: {self.model_id} v{self.model_version}",
            "",
            f"- Artifact schema: `{self.artifact_schema_version}`",
            f"- Safe format: `{self.safe_format}`",
            f"- Base model: `{self.base_model_id}`",
            f"- Base revision: `{self.base_model_revision or 'unspecified'}`",
            f"- Architecture: `{self.architecture}`",
            f"- Upstream licence: `{self.license_id}`",
            (f"- Parameters: {self.parameters_millions:.3f}M total, "
            f"{self.trainable_parameters:,} trainable"),
            f"- Tuning mode: `{self.tuning_mode}`",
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
            lines.append(f"| {key} | {_format_metric(metrics.get(key))} |")
        calibration = self.calibration
        lines.extend(
            [
                "",
                "## Calibration",
                "",
                f"- Method: `{calibration.get('method', 'temperature')}`",
                f"- Status: `{calibration.get('status')}`",
                f"- Temperature: {_format_metric(calibration.get('temperature'))}",
                (f"- Validation NLL before: "
                f"{_format_metric(calibration.get('validation_log_loss_before'))}"),
                (f"- Validation NLL after: "
                f"{_format_metric(calibration.get('validation_log_loss_after'))}"),
                "",
                "## Out-of-distribution thresholds",
                "",
                f"- Status: `{self.ood.get('status')}`",
                f"- Validation quantile: {_format_metric(self.ood.get('quantile'))}",
                f"- Samples: {self.ood.get('n_samples')}",
                (f"- Minimum maximum-probability: "
                f"{_format_metric(self.ood.get('max_probability_min'))}"),
                f"- Maximum entropy: {_format_metric(self.ood.get('entropy_max'))}",
                f"- Maximum energy: {_format_metric(self.ood.get('energy_max'))}",
                "",
                "## Prompt-injection review threshold",
                "",
                f"- Threshold: {_format_metric(self.injection_threshold)}",
                f"- Source: `{self.injection_threshold_source}`",
                ("- This threshold is a review-triage cutoff, not an "
                "authorization rule."),
                "",
                "## Limitations",
                "",
            ]
        )
        lines.extend(f"- {item}" for item in self.limitations)
        lines.extend(
            [
                "",
                "## Verification and advisory boundary",
                "",
                ("Load this artifact with "
                "`ml_engine.models.transformer.artifacts.load_transformer_artifact`; "
                "the loader verifies every checksum and the artifact-level hash "
                "before constructing a model. The artifact is marked advisory "
                "only and has no authorization effect."),
                "",
            ]
        )
        return "\n".join(lines)


@dataclass(frozen=True)
class LoadedTransformerArtifact:
    directory: Path
    manifest: TransformerArtifactManifest
    model: Any
    tokenizer: TokenizerPipeline
    classes: tuple[str, ...]
    calibration: TemperatureCalibration
    ood: OODThresholds
    device: str
    artifact_hash: str

    def predict_logits(self, texts: Sequence[str], *, batch_size: int = 16) -> np.ndarray:
        return predict_logits(
            self.model,
            self.tokenizer,
            list(texts),
            batch_size=batch_size,
            device=self.device,
        )

    def predict_logits_mc_dropout(
        self, texts: Sequence[str], *, batch_size: int = 16, samples: int = 8
    ) -> list[np.ndarray]:
        return predict_logits_mc_dropout(
            self.model,
            self.tokenizer,
            list(texts),
            batch_size=batch_size,
            device=self.device,
            samples=samples,
        )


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


def _artifact_files(root: Path) -> list[str]:
    files: list[str] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(root).as_posix()
        if relative in {"manifest.json", "checksums.json"}:
            continue
        files.append(relative)
    return files


def _safe_relative(name: str) -> bool:
    path = PurePosixPath(name)
    if path.is_absolute() or not path.parts:
        return False
    return all(part not in {"", ".", ".."} for part in path.parts)


def _environment() -> dict[str, str]:
    from importlib.metadata import PackageNotFoundError, version

    values: dict[str, str] = {}
    for package in (
        "torch",
        "transformers",
        "safetensors",
        "tokenizers",
        "sentencepiece",
        "peft",
        "numpy",
        "scipy",
        "pydantic",
    ):
        try:
            values[package] = version(package)
        except PackageNotFoundError:
            values[package] = "not-installed"
    values["python"] = sys.version.split()[0]
    values["platform"] = platform.platform()
    return values


def save_transformer_artifact(
    directory: str | Path,
    *,
    model: Any,
    tokenizer: TokenizerPipeline,
    candidate: ModelCandidate,
    classes: Sequence[str],
    model_version: str,
    experiment_id: str,
    experiment_config_hash: str,
    dataset_reference: DatasetReference,
    training_config: TrainingConfig,
    training_summary: Mapping[str, Any],
    calibration: TemperatureCalibration,
    ood: OODThresholds,
    validation_metrics: Mapping[str, Any],
    limitations: Sequence[str],
    injection_threshold: float | None = None,
    injection_threshold_source: str = "fixed_0.5",
    checkpoint_source: str | Path | None = None,
) -> TransformerArtifactManifest:
    """Write a hash-addressed artifact with a safe model checkpoint."""
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    checkpoint = target / "checkpoint"
    if checkpoint_source is not None:
        if checkpoint.exists():
            shutil.rmtree(checkpoint)
        shutil.copytree(Path(checkpoint_source), checkpoint)
    else:
        checkpoint.mkdir(parents=True, exist_ok=True)
        model.save_pretrained(str(checkpoint), safe_serialization=True)
        tokenizer.tokenizer.save_pretrained(str(checkpoint))
    if not any(path.suffix == ".safetensors" for path in checkpoint.rglob("*")):
        raise ArtifactError("checkpoint does not contain a safetensors weight file")

    _write_json(target / "classes.json", list(classes))
    _write_json(target / "calibration.json", calibration.to_dict())
    _write_json(target / "ood.json", ood.to_dict())
    _write_json(target / "training_config.json", training_config.model_dump(mode="json"))
    _write_json(target / "validation_metrics.json", dict(validation_metrics))
    _write_json(target / "training_summary.json", dict(training_summary))
    (target / "model_card.md").write_text(
        "# Transformer model card\n\nGenerated during artifact finalization.\n",
        encoding="utf-8",
    )

    parameters = training_summary.get("parameters", {})
    provisional = TransformerArtifactManifest(
        artifact_schema_version=ARTIFACT_SCHEMA_VERSION,
        safe_format=SAFE_FORMAT,
        model_id=candidate.model_id,
        model_version=model_version,
        base_model_id=candidate.hf_model_id,
        base_model_revision=candidate.revision,
        architecture=candidate.architecture,
        license_id=candidate.license_id,
        parameters_millions=candidate.parameters_millions,
        total_parameters=int(parameters.get("total_parameters", 0)),
        trainable_parameters=int(parameters.get("trainable_parameters", 1)),
        tuning_mode=str(parameters.get("tuning_mode", training_config.tuning_mode.value)),
        classes=tuple(classes),
        dataset=dataset_reference,
        experiment_id=experiment_id,
        experiment_config_hash=experiment_config_hash,
        training_config=training_config.model_dump(mode="json"),
        calibration=calibration.to_dict(),
        ood=ood.to_dict(),
        injection_threshold=injection_threshold,
        injection_threshold_source=injection_threshold_source,
        validation_metrics=dict(validation_metrics),
        training_summary=dict(training_summary),
        environment=_environment(),
        files=(),
        artifact_hash="sha256:" + "0" * 64,
        limitations=tuple(limitations),
    )
    (target / "model_card.md").write_text(provisional.to_markdown(), encoding="utf-8")

    files = _artifact_files(target)
    checksums = {name: _sha256_file(target / name) for name in files}
    _write_json(target / "checksums.json", checksums)
    populated = provisional.model_copy(update={"files": tuple(files)})
    manifest_payload = populated.model_dump(mode="json", exclude={"artifact_hash"})
    artifact_hash = "sha256:" + hashlib.sha256(
        canonical_json({"manifest": manifest_payload, "checksums": checksums})
    ).hexdigest()
    manifest = populated.model_copy(update={"artifact_hash": artifact_hash})
    _write_json(target / "manifest.json", manifest.model_dump(mode="json"))
    return manifest


def verify_transformer_artifact(directory: str | Path) -> dict[str, Any]:
    """Verify checksums, file coverage, paths and the advisory boundary."""
    target = Path(directory)
    manifest_path = target / "manifest.json"
    checksums_path = target / "checksums.json"
    if not manifest_path.is_file() or not checksums_path.is_file():
        raise ArtifactError("artifact manifest or checksums are missing")
    try:
        manifest = TransformerArtifactManifest.model_validate_json(
            manifest_path.read_text(encoding="utf-8")
        )
    except Exception as exc:
        raise ArtifactError(f"invalid transformer manifest: {exc}") from exc
    try:
        checksums = json.loads(checksums_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ArtifactError(f"invalid checksums.json: {exc}") from exc
    if not isinstance(checksums, dict):
        raise ArtifactError("checksums.json must contain an object")
    errors: list[str] = []
    if set(manifest.files) != set(checksums):
        errors.append("manifest file list does not match checksums")
    for name, expected in sorted(checksums.items()):
        if not isinstance(name, str) or not _safe_relative(name):
            errors.append("checksum entry has an unsafe file name")
            continue
        if not isinstance(expected, str) or not re.fullmatch(
            r"sha256:[0-9a-f]{64}", expected
        ):
            errors.append(f"invalid checksum value: {name}")
            continue
        path = target.joinpath(*PurePosixPath(name).parts)
        if not path.is_file():
            errors.append(f"missing file: {name}")
            continue
        if _sha256_file(path) != expected:
            errors.append(f"checksum mismatch: {name}")
    allowed_files = set(checksums) | {"manifest.json", "checksums.json"}
    actual_files = {
        path.relative_to(target).as_posix()
        for path in target.rglob("*")
        if path.is_file()
    }
    extras = sorted(actual_files - allowed_files)
    if extras:
        errors.append("unlisted artifact files: " + ", ".join(extras))
    if not manifest.advisory_only:
        errors.append("artifact is not marked advisory-only")
    if manifest.authorization_effect != ADVISORY_EFFECT:
        errors.append("artifact has a non-none authorization effect")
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


def _load_tokenizer(
    checkpoint: Path, training_config: dict[str, Any], model_id: str
) -> TokenizerPipeline:
    _, transformers = require_transformer_runtime()
    try:
        tokenizer = transformers.AutoTokenizer.from_pretrained(
            str(checkpoint), use_fast=True, trust_remote_code=False
        )
    except Exception as exc:  # pragma: no cover - artifact dependent
        raise ArtifactError(f"could not load artifact tokenizer: {exc}") from exc
    if tokenizer.pad_token is None:
        if tokenizer.eos_token is not None:
            tokenizer.pad_token = tokenizer.eos_token
        else:
            tokenizer.add_special_tokens({"pad_token": "[PAD]"})
    tokenizer.padding_side = "right"
    return TokenizerPipeline(
        tokenizer,
        model_id=model_id,
        max_length=int(training_config.get("max_length", 128)),
        max_input_chars=int(training_config.get("max_input_chars", 8_000)),
    )


def load_transformer_artifact(
    directory: str | Path, *, device: str = "cpu"
) -> LoadedTransformerArtifact:
    """Verify and load a transformer artifact for advisory inference."""
    target = Path(directory)
    verification = verify_transformer_artifact(target)
    if not verification["ok"]:
        raise ArtifactError(
            "artifact verification failed: " + "; ".join(verification["errors"])
        )
    manifest: TransformerArtifactManifest = verification["manifest"]
    classes = tuple(
        json.loads((target / "classes.json").read_text(encoding="utf-8"))
    )
    if classes != manifest.classes:
        raise ArtifactError("classes.json does not match the manifest")
    calibration = TemperatureCalibration.from_dict(
        json.loads((target / "calibration.json").read_text(encoding="utf-8"))
    )
    if calibration.to_dict() != manifest.calibration:
        raise ArtifactError("calibration.json does not match the manifest")
    ood = OODThresholds.from_dict(
        json.loads((target / "ood.json").read_text(encoding="utf-8"))
    )
    if ood.to_dict() != manifest.ood:
        raise ArtifactError("ood.json does not match the manifest")
    training_config = json.loads(
        (target / "training_config.json").read_text(encoding="utf-8")
    )
    if training_config != manifest.training_config:
        raise ArtifactError("training_config.json does not match the manifest")

    _torch, transformers = require_transformer_runtime()
    checkpoint = target / "checkpoint"
    tokenizer = _load_tokenizer(checkpoint, manifest.training_config, manifest.model_id)
    try:
        if (checkpoint / "adapter_config.json").is_file():
            peft = require_peft()
            model = transformers.AutoModelForSequenceClassification.from_pretrained(
                manifest.base_model_id,
                revision=manifest.base_model_revision,
                num_labels=len(classes),
                trust_remote_code=False,
            )
            model = peft.PeftModel.from_pretrained(model, str(checkpoint))
        else:
            model = transformers.AutoModelForSequenceClassification.from_pretrained(
                str(checkpoint),
                trust_remote_code=False,
            )
        model.to(device)
        model.eval()
    except Exception as exc:  # pragma: no cover - artifact/environment dependent
        raise ArtifactError(f"could not load transformer checkpoint: {exc}") from exc

    tokenizer_with_model = TokenizerPipeline(
        tokenizer.tokenizer,
        model_id=manifest.model_id,
        max_length=tokenizer.max_length,
        max_input_chars=tokenizer.max_input_chars,
    )
    return LoadedTransformerArtifact(
        directory=target,
        manifest=manifest,
        model=model,
        tokenizer=tokenizer_with_model,
        classes=classes,
        calibration=calibration,
        ood=ood,
        device=device,
        artifact_hash=manifest.artifact_hash,
    )


def artifact_reference(directory: str | Path, *, root: str | Path) -> str:
    target = Path(directory).resolve()
    root_path = Path(root).resolve()
    try:
        return target.relative_to(root_path).as_posix()
    except ValueError:
        return target.as_posix()


def artifact_size_bytes(directory: str | Path) -> int:
    target = Path(directory)
    return sum(path.stat().st_size for path in target.rglob("*") if path.is_file())
