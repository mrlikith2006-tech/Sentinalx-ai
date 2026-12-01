"""Content-addressed dataset versioning and reproducible bundle export.

A manifest is the authority for a dataset version: it records provenance,
licence, seed, split fingerprints, configuration hash and a content hash over
normalized records. Bundle export includes per-file checksums so a consumer can
verify that a split was not altered after publication.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ml_engine.training.quality import QualityReport
from ml_engine.training.schema import (
    LABEL_TAXONOMY,
    PIPELINE_NAME,
    PIPELINE_VERSION,
    SCHEMA_VERSION,
    DatasetManifest,
    DatasetRecord,
    DatasetReference,
    LicenseViolation,
    ManifestError,
    PipelineMetadata,
    PreprocessingConfig,
    ProcessedRecord,
    SecurityCategory,
    SourceMetadata,
    canonical_json,
    sha256_bytes,
    sha256_text,
)
from ml_engine.training.splitting import SPLIT_NAMES


def record_fingerprint(record: DatasetRecord) -> str:
    payload = {
        "record_id": record.record_id,
        "text": record.text,
        "label": record.label.value,
        "group_id": record.group_id,
        "source_id": record.source_id,
        "event_time": record.event_time.isoformat() if record.event_time else None,
        "metadata": record.metadata,
    }
    return sha256_bytes(canonical_json(payload))


def split_fingerprint(records: Sequence[DatasetRecord]) -> str:
    payload = [record_fingerprint(record) for record in sorted(records, key=lambda item: item.record_id)]
    return sha256_bytes(canonical_json(payload))


def compute_content_hash(
    splits: Mapping[str, Sequence[DatasetRecord]],
    *,
    seed: int,
    config_hash: str,
) -> str:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "label_taxonomy": LABEL_TAXONOMY,
        "seed": seed,
        "config_hash": config_hash,
        "splits": {
            name: [
                record_fingerprint(record)
                for record in sorted(splits.get(name, ()), key=lambda item: item.record_id)
            ]
            for name in SPLIT_NAMES
        },
    }
    return sha256_bytes(canonical_json(payload))


def _label_distribution(records: Sequence[DatasetRecord]) -> dict[str, int]:
    counts = {label.value: 0 for label in SecurityCategory}
    for record in records:
        counts[record.label.value] += 1
    return {key: value for key, value in counts.items() if value}


def build_manifest(
    *,
    config: PreprocessingConfig,
    source: SourceMetadata,
    splits: Mapping[str, Sequence[DatasetRecord]],
    content_hash: str,
    generated_at: datetime | None = None,
    limitations: Sequence[str] = (),
) -> DatasetManifest:
    now = generated_at or datetime.now(UTC)
    all_records = [record for name in SPLIT_NAMES for record in splits.get(name, ())]
    config_hash = config.fingerprint()
    reference = DatasetReference(
        dataset_id=config.dataset_id,
        version=config.dataset_version,
        content_hash=content_hash,
        record_count=len(all_records),
        license_id=source.provenance.license.license_id,
        generated_at=now,
    )
    transformations = tuple(source.provenance.transformations) + (
        "schema_validation",
        "label_normalization",
        "text_normalization",
        "sensitive_redaction" if config.redact_sensitive else "redaction_disabled",
        "duplicate_removal" if config.deduplicate else "deduplication_disabled",
        f"split:{config.split_strategy}",
        "feature_extraction",
    )
    provenance = source.provenance.model_copy(
        update={"transformations": tuple(dict.fromkeys(transformations))}
    )
    pipeline = PipelineMetadata(
        pipeline_name=PIPELINE_NAME,
        pipeline_version=PIPELINE_VERSION,
        seed=config.seed,
        split_strategy=config.split_strategy,
        config_hash=config_hash,
        created_at=now,
    )
    return DatasetManifest(
        dataset_id=config.dataset_id,
        name=config.name,
        version=config.dataset_version,
        created_at=now,
        record_count=len(all_records),
        split_counts={name: len(splits.get(name, ())) for name in SPLIT_NAMES},
        label_distribution=_label_distribution(all_records),
        split_fingerprints={
            name: split_fingerprint(splits.get(name, ())) for name in SPLIT_NAMES
        },
        content_hash=content_hash,
        provenance=provenance,
        pipeline=pipeline,
        research_reference=reference,
        limitations=tuple(dict.fromkeys((*config.limitations, *limitations))),
    )


@dataclass(frozen=True)
class BundleResult:
    directory: Path
    manifest: DatasetManifest
    checksums: Mapping[str, str]
    wrote_text: bool
    wrote_features: bool


def _write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _write_jsonl(path: Path, records: Sequence[ProcessedRecord], *, include_text: bool,
                 include_features: bool) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(
                json.dumps(
                    record.to_export(
                        include_text=include_text,
                        include_features=include_features,
                    ),
                    sort_keys=True,
                    ensure_ascii=False,
                )
                + "\n"
            )


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return "sha256:" + digest.hexdigest()


def write_bundle(
    directory: str | Path,
    *,
    manifest: DatasetManifest,
    splits: Mapping[str, Sequence[ProcessedRecord]],
    quality: QualityReport,
    include_text: bool = True,
    include_features: bool = True,
) -> BundleResult:
    """Write a versioned bundle and a checksum manifest.

    Text export requires a licence that permits redistribution. A caller that
    only needs features can set ``include_text=False``.
    """
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    if include_text and not manifest.provenance.license.redistribution_allowed:
        raise LicenseViolation(
            "licence does not permit redistribution of normalized text; "
            "use include_text=False"
        )
    manifest_path = target / "manifest.json"
    _write_json(manifest_path, manifest.model_dump(mode="json"))
    _write_json(target / "quality_report.json", quality.model_dump(mode="json"))
    (target / "quality_report.md").write_text(quality.to_markdown(), encoding="utf-8")
    for name in SPLIT_NAMES:
        _write_jsonl(
            target / f"{name}.jsonl",
            splits.get(name, ()),
            include_text=include_text,
            include_features=include_features,
        )
    checksums: dict[str, str] = {}
    for name in sorted(path.name for path in target.iterdir() if path.is_file()):
        if name == "checksums.json":
            continue
        checksums[name] = _sha256_file(target / name)
    _write_json(target / "checksums.json", checksums)
    return BundleResult(
        directory=target,
        manifest=manifest,
        checksums=checksums,
        wrote_text=include_text,
        wrote_features=include_features,
    )


def read_manifest(path: str | Path) -> DatasetManifest:
    target = Path(path)
    if target.is_dir():
        target = target / "manifest.json"
    if not target.is_file():
        raise ManifestError(f"manifest not found: {target}")
    try:
        value = json.loads(target.read_text(encoding="utf-8"))
        return DatasetManifest.model_validate(value)
    except Exception as exc:
        raise ManifestError(f"invalid manifest {target}: {exc}") from exc


def verify_bundle(directory: str | Path) -> dict[str, Any]:
    """Verify checksums and manifest-level split counts for an exported bundle."""
    target = Path(directory)
    manifest = read_manifest(target)
    errors: list[str] = []
    checksum_path = target / "checksums.json"
    if not checksum_path.is_file():
        raise ManifestError("checksums.json is missing")
    checksums = json.loads(checksum_path.read_text(encoding="utf-8"))
    if not isinstance(checksums, dict):
        raise ManifestError("checksums.json must contain an object")
    for name, expected in checksums.items():
        path = target / name
        if not path.is_file():
            errors.append(f"missing file: {name}")
            continue
        actual = _sha256_file(path)
        if actual != expected:
            errors.append(f"checksum mismatch: {name}")
    for name in SPLIT_NAMES:
        path = target / f"{name}.jsonl"
        if path.is_file():
            count = sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
            if count != manifest.split_counts.get(name):
                errors.append(
                    f"split count mismatch: {name} has {count}, manifest says "
                    f"{manifest.split_counts.get(name)}"
                )
    return {
        "ok": not errors,
        "errors": tuple(errors),
        "manifest": manifest,
        "split_counts": dict(manifest.split_counts),
    }


def manifest_digest(manifest: DatasetManifest) -> str:
    """Stable digest of the manifest excluding wall-clock generation fields."""
    payload = manifest.model_dump(mode="json", exclude={"created_at"})
    payload["pipeline"].pop("created_at", None)
    payload["research_reference"].pop("generated_at", None)
    return sha256_bytes(canonical_json(payload))


def dataset_reference(manifest: DatasetManifest) -> DatasetReference:
    return manifest.research_reference


def reference_json(manifest: DatasetManifest) -> str:
    """Minimized JSON reference for Qwen/research metadata handoff."""
    return json.dumps(
        manifest.research_reference.model_dump(mode="json"),
        indent=2,
        sort_keys=True,
    ) + "\n"


def text_fingerprint(text: str) -> str:
    return sha256_text(text)
