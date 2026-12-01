"""Local registry and versioning for experimental transformer artifacts.

The baseline registry records sklearn feature models. Transformer artifacts
have a different provenance (pretrained revision, tuning mode, calibration and
OOD configuration), so they use a separate registry document rather than
changing the frozen baseline schema.

A registry entry is a pointer plus measured metadata. It never grants authority:
every entry is advisory-only.
"""
from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

REGISTRY_SCHEMA_VERSION = "1.0.0"
REGISTRY_NAME = "sentinelai-x-transformer-models"
ADVISORY_EFFECT = "none"


class TransformerRegistryError(ValueError):
    """Base registry error."""


class TransformerRegistryConflict(TransformerRegistryError):
    """A model version already exists with different provenance."""


class TransformerRegistryEntry(BaseModel):
    """One registered transformer artifact version."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    model_id: str
    model_version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    base_model_id: str
    base_model_revision: str | None = None
    architecture: str
    license_id: str
    tuning_mode: str
    artifact_path: str
    artifact_hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    dataset_id: str
    dataset_version: str
    dataset_content_hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    experiment_id: str
    experiment_config_hash: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    status: str = "experimental_transformer"
    validation_metrics: dict[str, Any] = Field(default_factory=dict)
    test_metrics: dict[str, Any] | None = None
    calibration: dict[str, Any] = Field(default_factory=dict)
    compute: dict[str, Any] = Field(default_factory=dict)
    advisory_only: bool = True
    authorization_effect: str = ADVISORY_EFFECT
    limitations: tuple[str, ...] = ()


class TransformerRegistryDocument(BaseModel):
    """The registry file contents."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: str = REGISTRY_SCHEMA_VERSION
    registry: str = REGISTRY_NAME
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    entries: tuple[TransformerRegistryEntry, ...] = ()


class TransformerModelRegistry:
    """Local, mutable registry with conflict checks on model versions."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.document = self.load()

    def load(self) -> TransformerRegistryDocument:
        if not self.path.is_file():
            return TransformerRegistryDocument()
        try:
            return TransformerRegistryDocument.model_validate_json(
                self.path.read_text(encoding="utf-8")
            )
        except Exception as exc:
            raise TransformerRegistryError(
                f"invalid transformer registry {self.path}: {exc}"
            ) from exc

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.document = self.document.model_copy(
            update={"updated_at": datetime.now(UTC)}
        )
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(
                self.document.model_dump(mode="json"), indent=2, sort_keys=True
            )
            + "\n",
            encoding="utf-8",
        )
        temporary.replace(self.path)

    def find(
        self, model_id: str, version: str | None = None
    ) -> TransformerRegistryEntry | None:
        matches = [
            entry
            for entry in self.document.entries
            if entry.model_id == model_id
            and (version is None or entry.model_version == version)
        ]
        if not matches:
            return None
        return max(matches, key=lambda entry: entry.created_at)

    def entries_for(self, model_id: str) -> tuple[TransformerRegistryEntry, ...]:
        return tuple(
            entry
            for entry in self.document.entries
            if entry.model_id == model_id
        )

    def next_version(self, model_id: str, *, base: str = "0.1.0") -> str:
        entries = self.entries_for(model_id)
        if not entries:
            return base
        major, minor, _ = (int(part) for part in base.split("."))
        patches: list[int] = []
        for entry in entries:
            parts = entry.model_version.split(".")
            if len(parts) == 3 and int(parts[0]) == major and int(parts[1]) == minor:
                patches.append(int(parts[2]))
        return f"{major}.{minor}.{(max(patches) + 1) if patches else 0}"

    def register(
        self,
        entry: TransformerRegistryEntry,
        *,
        allow_replace: bool = False,
    ) -> str:
        existing_index: int | None = None
        existing: TransformerRegistryEntry | None = None
        for index, current in enumerate(self.document.entries):
            if (
                current.model_id == entry.model_id
                and current.model_version == entry.model_version
            ):
                existing_index = index
                existing = current
                break
        if existing_index is not None and existing is not None:
            if existing.artifact_hash == entry.artifact_hash:
                entries = list(self.document.entries)
                entries[existing_index] = entry
                self.document = self.document.model_copy(
                    update={"entries": tuple(entries)}
                )
                self.save()
                return "updated"
            if not allow_replace:
                raise TransformerRegistryConflict(
                    f"{entry.model_id} v{entry.model_version} already exists with a "
                    "different artifact hash; use a new version or explicit replace"
                )
            if (
                existing.dataset_content_hash != entry.dataset_content_hash
                or existing.experiment_config_hash != entry.experiment_config_hash
            ):
                raise TransformerRegistryConflict(
                    "replacement refused: dataset or experiment configuration "
                    "changed; register a new version instead"
                )
            entries = list(self.document.entries)
            entries[existing_index] = entry
            self.document = self.document.model_copy(
                update={"entries": tuple(entries)}
            )
            self.save()
            return "replaced"
        self.document = self.document.model_copy(
            update={"entries": self.document.entries + (entry,)}
        )
        self.save()
        return "registered"

    def summary(self) -> list[dict[str, Any]]:
        return [
            {
                "model_id": entry.model_id,
                "model_version": entry.model_version,
                "base_model_id": entry.base_model_id,
                "artifact_path": entry.artifact_path,
                "artifact_hash": entry.artifact_hash,
                "validation_f1_macro": entry.validation_metrics.get("f1_macro"),
                "test_f1_macro": (
                    entry.test_metrics.get("f1_macro")
                    if entry.test_metrics
                    else None
                ),
                "status": entry.status,
                "advisory_only": entry.advisory_only,
                "authorization_effect": entry.authorization_effect,
            }
            for entry in self.document.entries
        ]


def build_transformer_entry(
    *,
    manifest: Any,
    artifact_path: str,
    validation_metrics: dict[str, Any],
    test_metrics: dict[str, Any] | None,
    compute: dict[str, Any],
    limitations: Sequence[str],
) -> TransformerRegistryEntry:
    """Create a registry entry from a verified artifact manifest."""
    return TransformerRegistryEntry(
        model_id=manifest.model_id,
        model_version=manifest.model_version,
        base_model_id=manifest.base_model_id,
        base_model_revision=manifest.base_model_revision,
        architecture=manifest.architecture,
        license_id=manifest.license_id,
        tuning_mode=manifest.tuning_mode,
        artifact_path=artifact_path,
        artifact_hash=manifest.artifact_hash,
        dataset_id=manifest.dataset.dataset_id,
        dataset_version=manifest.dataset.version,
        dataset_content_hash=manifest.dataset.content_hash,
        experiment_id=manifest.experiment_id,
        experiment_config_hash=manifest.experiment_config_hash,
        validation_metrics=dict(validation_metrics),
        test_metrics=dict(test_metrics) if test_metrics is not None else None,
        calibration=dict(manifest.calibration),
        compute=dict(compute),
        advisory_only=True,
        authorization_effect=ADVISORY_EFFECT,
        limitations=tuple(limitations),
    )
