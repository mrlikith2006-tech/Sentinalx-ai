"""Local model registry for version and artifact-hash tracking."""
from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ml_engine.models.baseline.config import FeatureSet, ModelFamily


class RegistryError(ValueError):
    """Base registry error."""


class RegistryConflict(RegistryError):
    """A model version already exists with different training provenance."""


class RegistryEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    model_id: str
    model_version: str
    family: ModelFamily
    feature_set: FeatureSet
    artifact_path: str
    artifact_hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    dataset_id: str
    dataset_version: str
    dataset_content_hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    experiment_id: str
    experiment_config_hash: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    status: str = "experimental_baseline"
    validation_metrics: dict[str, Any] = Field(default_factory=dict)
    test_metrics: dict[str, Any] | None = None
    limitations: tuple[str, ...] = ()
    notes: str = ""


class RegistryDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    registry_version: str = "1.0.0"
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    entries: list[RegistryEntry] = Field(default_factory=list)


class ModelRegistry:
    """A JSON registry that is safe to inspect and easy to review in git."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.document = self._load()

    def _load(self) -> RegistryDocument:
        if not self.path.is_file():
            return RegistryDocument()
        try:
            return RegistryDocument.model_validate_json(
                self.path.read_text(encoding="utf-8")
            )
        except Exception as exc:
            raise RegistryError(f"invalid model registry {self.path}: {exc}") from exc

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.document = self.document.model_copy(
            update={"updated_at": datetime.now(UTC)}
        )
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(self.document.model_dump(mode="json"), indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
        temporary.replace(self.path)

    def find(self, model_id: str, version: str | None = None) -> RegistryEntry | None:
        matches = [
            entry
            for entry in self.document.entries
            if entry.model_id == model_id
            and (version is None or entry.model_version == version)
        ]
        if not matches:
            return None
        return max(matches, key=lambda entry: entry.created_at)

    def entries_for(self, model_id: str) -> tuple[RegistryEntry, ...]:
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
        patches = []
        for entry in entries:
            parts = entry.model_version.split(".")
            if len(parts) == 3 and int(parts[0]) == major and int(parts[1]) == minor:
                patches.append(int(parts[2]))
        return f"{major}.{minor}.{(max(patches) + 1) if patches else 0}"

    def register(
        self,
        entry: RegistryEntry,
        *,
        allow_replace: bool = False,
    ) -> str:
        existing_index = None
        for index, current in enumerate(self.document.entries):
            if (
                current.model_id == entry.model_id
                and current.model_version == entry.model_version
            ):
                existing_index = index
                existing = current
                break
        else:
            existing = None
        if existing_index is not None and existing is not None:
            if existing.artifact_hash == entry.artifact_hash:
                self.document.entries[existing_index] = entry
                self.save()
                return "updated"
            if not allow_replace:
                raise RegistryConflict(
                    f"{entry.model_id} v{entry.model_version} already exists with a "
                    "different artifact hash; use a new version or explicit replace"
                )
            if (
                existing.dataset_content_hash != entry.dataset_content_hash
                or existing.experiment_config_hash != entry.experiment_config_hash
            ):
                raise RegistryConflict(
                    "replacement refused: dataset or experiment configuration changed; "
                    "register a new version instead"
                )
            self.document.entries[existing_index] = entry
            self.save()
            return "replaced"
        self.document.entries.append(entry)
        self.save()
        return "registered"

    def summary(self) -> list[dict[str, Any]]:
        return [
            {
                "model_id": entry.model_id,
                "model_version": entry.model_version,
                "artifact_path": entry.artifact_path,
                "artifact_hash": entry.artifact_hash,
                "validation_f1_macro": entry.validation_metrics.get("f1_macro"),
                "test_f1_macro": (
                    entry.test_metrics.get("f1_macro") if entry.test_metrics else None
                ),
                "status": entry.status,
            }
            for entry in self.document.entries
        ]


def build_entry(
    *,
    manifest,
    artifact_path: str,
    validation_metrics: dict[str, Any],
    test_metrics: dict[str, Any] | None,
    limitations: Sequence[str],
    notes: str = "",
) -> RegistryEntry:
    return RegistryEntry(
        model_id=manifest.model_id,
        model_version=manifest.model_version,
        family=manifest.family,
        feature_set=manifest.feature_set,
        artifact_path=artifact_path,
        artifact_hash=manifest.artifact_hash,
        dataset_id=manifest.dataset.dataset_id,
        dataset_version=manifest.dataset.version,
        dataset_content_hash=manifest.dataset.content_hash,
        experiment_id=manifest.experiment_id,
        experiment_config_hash=manifest.experiment_config_hash,
        validation_metrics=dict(validation_metrics),
        test_metrics=dict(test_metrics) if test_metrics is not None else None,
        limitations=tuple(limitations),
        notes=notes,
    )
