"""End-to-end defensive dataset ingestion and preprocessing pipeline.

Run the bundled synthetic dataset:

    python -m ml_engine.training.preprocessing --source synthetic \
        --output ml_engine/artifacts/synthetic-v1 --include-text

The pipeline is deterministic for a fixed source, configuration and seed. It
validates provenance/licence, normalizes and redacts content, removes
duplicates, split-assigns records without fitting on the test data, extracts
features, checks leakage, and writes a content-addressed bundle.
"""
from __future__ import annotations

import argparse
import json
import re
from collections.abc import Mapping, Sequence
from collections.abc import Mapping as MappingABC
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ml_engine.training.catalog import LicensePolicy
from ml_engine.training.normalization import (
    RedactionResult,
    normalize_label,
    normalize_text,
    redact_sensitive,
    sanitize_metadata,
)
from ml_engine.training.quality import (
    QualityCounters,
    QualityReport,
    build_quality_report,
)
from ml_engine.training.schema import (
    SCHEMA_VERSION,
    DatasetError,
    DatasetManifest,
    DatasetRecord,
    DatasetSchemaError,
    PreprocessingConfig,
    ProcessedRecord,
    Provenance,
    Purpose,
    SecurityCategory,
    SourceMetadata,
    parse_timestamp,
    sha256_text,
)
from ml_engine.training.sources import DatasetSource, JsonlDatasetSource
from ml_engine.training.splitting import (
    LeakageReport,
    SplitConfig,
    check_leakage,
    split_dataset,
)
from ml_engine.training.synthetic import SyntheticSecurityEventSource
from ml_engine.training.tokenization import FeatureExtractor
from ml_engine.training.versioning import (
    build_manifest,
    compute_content_hash,
    record_fingerprint,
    write_bundle,
)

_ALLOWED_FIELDS = frozenset(
    {"record_id", "text", "label", "group_id", "event_time", "metadata", "source_id"}
)
_MISSING = object()


class RecordDropped(DatasetSchemaError):
    """Internal control-flow error carrying a quality-report drop reason."""

    def __init__(self, reason: str, message: str | None = None) -> None:
        self.reason = reason
        super().__init__(message or reason)


@dataclass(frozen=True)
class PreparedRecord:
    record: DatasetRecord
    redactions: int = 0
    truncated: bool = False


@dataclass(frozen=True)
class PreprocessingResult:
    config: PreprocessingConfig
    source: SourceMetadata
    splits: Mapping[str, tuple[ProcessedRecord, ...]]
    manifest: DatasetManifest
    quality: QualityReport
    leakage: LeakageReport
    counters: QualityCounters

    @property
    def train(self) -> tuple[ProcessedRecord, ...]:
        return self.splits["train"]

    @property
    def validation(self) -> tuple[ProcessedRecord, ...]:
        return self.splits["validation"]

    @property
    def test(self) -> tuple[ProcessedRecord, ...]:
        return self.splits["test"]

    def split(self, name: str) -> tuple[ProcessedRecord, ...]:
        try:
            return self.splits[name]
        except KeyError as exc:
            raise KeyError(f"unknown split {name!r}") from exc


class PreprocessingPipeline:
    """Deterministic, fail-closed preprocessing orchestrator."""

    def __init__(
        self,
        config: PreprocessingConfig | None = None,
        *,
        license_policy: LicensePolicy | None = None,
    ) -> None:
        self.config = config or PreprocessingConfig()
        self.license_policy = license_policy or LicensePolicy.default()

    def run(self, source: DatasetSource) -> PreprocessingResult:
        metadata = source.metadata
        self.license_policy.validate_or_raise(
            metadata.provenance.license,
            purpose=self.config.purpose,
            redistribution=self.config.redistribute,
        )
        counters = QualityCounters()
        prepared: list[PreparedRecord] = []
        seen: dict[str, DatasetRecord] = {}
        warnings: list[str] = []

        for index, raw in enumerate(source.iter_records()):
            counters.input_records += 1
            try:
                item = self._prepare_record(raw, index, metadata, counters)
            except DatasetSchemaError as exc:
                reason = getattr(exc, "reason", None) or "schema_error"
                counters.drop(str(reason))
                warnings.append(f"row {index}: {exc}")
                continue
            if item is None:
                continue
            record = item.record
            if self.config.deduplicate:
                previous = seen.get(record.text)
                if previous is not None:
                    counters.duplicates_removed += 1
                    if previous.label is not record.label:
                        counters.label_conflicts += 1
                        warnings.append(
                            f"duplicate text {record.record_id!r} had label "
                            f"{record.label.value}; first label {previous.label.value} kept"
                        )
                    continue
                seen[record.text] = record
            counters.redactions += item.redactions
            if item.truncated:
                counters.truncated_records += 1
            prepared.append(item)

        if len(prepared) < self.config.min_records:
            raise DatasetError(
                f"only {len(prepared)} usable records; minimum is {self.config.min_records}"
            )
        counters.accepted_records = len(prepared)
        records = [item.record for item in prepared]
        warnings = warnings[:50]

        split_config = SplitConfig(
            train_ratio=self.config.train_ratio,
            validation_ratio=self.config.validation_ratio,
            test_ratio=self.config.test_ratio,
            strategy=self.config.split_strategy,
            seed=self.config.seed,
        )
        split_result = split_dataset(records, split_config)
        concept_splits = split_result.as_mapping()
        leakage = check_leakage(
            concept_splits,
            strategy=self.config.split_strategy,
            allow_group_overlap=self.config.allow_group_overlap,
            allow_temporal_overlap=self.config.allow_temporal_overlap,
        )
        if self.config.enforce_leakage_free:
            leakage.assert_clean()
        warnings.extend(split_result.warnings)

        extractor = FeatureExtractor(
            token_limit=self.config.token_limit,
            dimensions=self.config.hash_dimensions,
        )
        processed: dict[str, tuple[ProcessedRecord, ...]] = {}
        redaction_counts = {
            item.record.record_id: item.redactions for item in prepared
        }
        truncation_flags = {
            item.record.record_id: item.truncated for item in prepared
        }
        for name in ("train", "validation", "test"):
            items: list[ProcessedRecord] = []
            for record in concept_splits[name]:
                tokens, features = extractor.extract(
                    record.text, metadata=record.metadata
                )
                items.append(
                    ProcessedRecord(
                        record_id=record.record_id,
                        text=record.text,
                        label=record.label,
                        group_id=record.group_id,
                        source_id=record.source_id,
                        event_time=record.event_time,
                        metadata=record.metadata,
                        split=name,
                        content_hash=record_fingerprint(record),
                        token_count=len(tokens),
                        features=features,
                        redactions=redaction_counts.get(record.record_id, 0),
                        truncated=truncation_flags.get(record.record_id, False),
                    )
                )
            processed[name] = tuple(items)

        config_hash = self.config.fingerprint()
        content_hash = compute_content_hash(
            concept_splits, seed=self.config.seed, config_hash=config_hash
        )
        limitations = self._limitations(metadata)
        manifest = build_manifest(
            config=self.config,
            source=metadata,
            splits=concept_splits,
            content_hash=content_hash,
            limitations=limitations,
        )
        quality = build_quality_report(
            dataset_id=self.config.dataset_id,
            dataset_version=self.config.dataset_version,
            source_id=metadata.source_id,
            source_name=metadata.name,
            license_id=metadata.provenance.license.license_id,
            schema_version=SCHEMA_VERSION,
            counters=counters,
            splits=processed,
            leakage=leakage,
            config_hash=config_hash,
            content_hash=content_hash,
            warnings=warnings,
            limitations=limitations,
        )
        return PreprocessingResult(
            config=self.config,
            source=metadata,
            splits=processed,
            manifest=manifest,
            quality=quality,
            leakage=leakage,
            counters=counters,
        )

    def _limitations(self, source: SourceMetadata) -> tuple[str, ...]:
        items = [
            "In-process pipeline with in-memory records; no durable storage is provided.",
            "Feature hashing and lexical tokenization are not a calibrated detector.",
            "This pipeline does not train, promote or authorize a model.",
            "External benchmark data is metadata-only unless separately approved and imported.",
        ]
        if source.provenance.source_type == "synthetic":
            items.append("Bundled records are abstract synthetic descriptions, not real prompts.")
        if source.provenance.license.license_id.startswith("LicenseRef-"):
            items.append("Custom licence terms require owner review before external distribution.")
        return tuple(items)

    def _prepare_record(
        self,
        raw: Any,
        index: int,
        source: SourceMetadata,
        counters: QualityCounters,
    ) -> PreparedRecord | None:
        if not isinstance(raw, MappingABC):
            raise DatasetSchemaError("record must be a mapping")
        normalized: dict[str, Any] = {}
        for key, value in raw.items():
            if not isinstance(key, str):
                raise DatasetSchemaError("record keys must be strings")
            clean_key = re.sub(r"[\s-]+", "_", key.strip().casefold())
            if not clean_key:
                raise DatasetSchemaError("record contains a blank key")
            if clean_key in normalized:
                raise DatasetSchemaError(f"duplicate normalized field {clean_key!r}")
            normalized[clean_key] = value
        unknown = set(normalized) - _ALLOWED_FIELDS
        if unknown and self.config.unknown_fields == "error":
            raise DatasetSchemaError(
                "unknown fields: " + ", ".join(sorted(unknown))
            )
        counters.unknown_fields_ignored += len(unknown)

        record_id = self._record_id(normalized, index, source, counters)
        label = self._label(normalized, counters)
        text_value = normalized.get("text", _MISSING)
        if text_value is _MISSING or self._is_blank(text_value):
            counters.missing_values["text"] += 1
            if self.config.missing_text == "error":
                raise DatasetSchemaError("text is required")
            counters.drop("missing_text")
            return None
        if not isinstance(text_value, str):
            raise DatasetSchemaError("text must be a string")

        group_id = self._group_id(normalized, counters)
        event_time = self._event_time(normalized, counters)
        metadata = self._metadata(normalized.get("metadata"))

        redaction = (
            redact_sensitive(text_value)
            if self.config.redact_sensitive
            else RedactionResult(text=text_value)
        )
        if self.config.long_text == "error":
            normalized_text = normalize_text(redaction.text)
            if len(normalized_text.text) > self.config.max_text_chars:
                raise DatasetSchemaError(
                    f"text exceeds {self.config.max_text_chars} characters"
                )
            truncated = False
        else:
            normalized_text = normalize_text(
                redaction.text, max_chars=self.config.max_text_chars
            )
            truncated = normalized_text.truncated
        if not normalized_text.text:
            counters.drop("empty_text")
            return None

        try:
            record = DatasetRecord(
                record_id=record_id,
                text=normalized_text.text,
                label=label,
                group_id=group_id,
                source_id=source.source_id,
                event_time=event_time,
                metadata=metadata,
            )
        except ValidationError as exc:
            raise DatasetSchemaError(
                f"record failed schema validation ({exc.error_count()} issue(s))"
            ) from exc
        return PreparedRecord(
            record=record,
            redactions=redaction.total,
            truncated=truncated,
        )

    @staticmethod
    def _is_blank(value: Any) -> bool:
        return value is None or (isinstance(value, str) and not value.strip())

    def _record_id(
        self,
        normalized: Mapping[str, Any],
        index: int,
        source: SourceMetadata,
        counters: QualityCounters,
    ) -> str:
        value = normalized.get("record_id", _MISSING)
        if value is _MISSING or self._is_blank(value):
            counters.missing_values["record_id"] += 1
            if self.config.missing_record_id == "error":
                raise DatasetSchemaError("record_id is required")
            material = json.dumps(
                {key: normalized[key] for key in sorted(normalized)},
                sort_keys=True,
                default=str,
            )
            return f"{source.source_id}-{sha256_text(material)[7:23]}"
        if not isinstance(value, str):
            raise DatasetSchemaError("record_id must be a string")
        return value.strip()

    def _label(
        self, normalized: Mapping[str, Any], counters: QualityCounters
    ) -> SecurityCategory:
        value = normalized.get("label", _MISSING)
        if value is _MISSING or self._is_blank(value):
            counters.missing_values["label"] += 1
            if self.config.missing_label == "error":
                raise DatasetSchemaError("label is required")
            if self.config.missing_label == "drop":
                raise RecordDropped("missing_label", "label is required by drop policy")
            return SecurityCategory.UNKNOWN
        try:
            return normalize_label(value)
        except DatasetSchemaError:
            if self.config.invalid_label == "unknown":
                return SecurityCategory.UNKNOWN
            if self.config.invalid_label == "drop":
                raise RecordDropped("invalid_label", f"invalid label {value!r}")
            raise DatasetSchemaError(f"invalid label {value!r}")

    def _group_id(
        self, normalized: Mapping[str, Any], counters: QualityCounters
    ) -> str:
        value = normalized.get("group_id", _MISSING)
        if value is _MISSING or self._is_blank(value):
            counters.missing_values["group_id"] += 1
            if self.config.missing_group == "error":
                raise DatasetSchemaError("group_id is required")
            if self.config.missing_group == "drop":
                raise RecordDropped("missing_group", "group_id is required by drop policy")
            return self.config.default_group
        if not isinstance(value, str):
            raise DatasetSchemaError("group_id must be a string")
        return value.strip()

    def _event_time(
        self, normalized: Mapping[str, Any], counters: QualityCounters
    ) -> datetime | None:
        value = normalized.get("event_time", _MISSING)
        if value is _MISSING or self._is_blank(value):
            counters.missing_values["event_time"] += 1
            if self.config.missing_time == "error":
                raise DatasetSchemaError("event_time is required")
            if self.config.missing_time == "drop":
                raise RecordDropped("missing_time", "event_time is required by drop policy")
            return None
        try:
            return parse_timestamp(value)
        except (TypeError, ValueError) as exc:
            raise DatasetSchemaError(str(exc)) from exc

    def _metadata(self, value: Any) -> dict[str, str]:
        if value is None or value == "":
            return {}
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError as exc:
                raise DatasetSchemaError("metadata string must contain JSON") from exc
        try:
            return sanitize_metadata(value, redact=self.config.redact_sensitive)
        except DatasetSchemaError:
            raise
        except Exception as exc:
            raise DatasetSchemaError(f"invalid metadata: {exc}") from exc


def build_local_jsonl_source(
    path: str | Path,
    *,
    license_id: str,
    source_name: str | None = None,
    source_id: str = "local-jsonl",
    source_type: str = "abstract_event_metadata",
    license_uri: str | None = None,
    redistribution_allowed: bool = False,
    commercial_use_allowed: bool = False,
) -> JsonlDatasetSource:
    """Build a local source with explicit provenance and licence metadata."""
    from ml_engine.training.schema import LicenseInfo

    license_info = LicenseInfo(
        license_id=license_id,
        license_uri=license_uri,
        redistribution_allowed=redistribution_allowed,
        commercial_use_allowed=commercial_use_allowed,
    )
    metadata = SourceMetadata(
        source_id=source_id,
        name=source_name or Path(path).name,
        description="Locally supplied dataset; caller attests to provenance and licence.",
        provenance=Provenance(
            source_type=source_type,  # type: ignore[arg-type]
            source_name=source_name or Path(path).name,
            source_uri=str(Path(path)),
            creator="local operator",
            collected_at=datetime.now(UTC),
            license=license_info,
            notes=("Locally supplied; not downloaded by this repository.",),
        ),
    )
    return JsonlDatasetSource(path, metadata)


def dataset_version_info(result: PreprocessingResult) -> dict[str, Any]:
    """Return the reproducibility fields that identify a dataset version.

    The content hash covers normalized records and the split assignment; the
    manifest digest excludes wall-clock fields and is stable across reruns.
    """
    manifest = result.manifest
    from ml_engine.training.versioning import manifest_digest

    return {
        "dataset_id": manifest.dataset_id,
        "dataset_version": manifest.version,
        "content_hash": manifest.content_hash,
        "manifest_digest": manifest_digest(manifest),
        "config_hash": manifest.pipeline.config_hash,
        "pipeline_name": manifest.pipeline.pipeline_name,
        "pipeline_version": manifest.pipeline.pipeline_version,
        "seed": manifest.pipeline.seed,
        "split_strategy": manifest.pipeline.split_strategy,
        "record_count": manifest.record_count,
        "split_counts": dict(manifest.split_counts),
        "split_fingerprints": dict(manifest.split_fingerprints),
        "label_distribution": dict(manifest.label_distribution),
        "generated_at": manifest.created_at.isoformat(),
        "license_id": manifest.provenance.license.license_id,
        "limitations": list(manifest.limitations),
    }


def load_preprocessing_config(path: str | Path) -> PreprocessingConfig:
    """Load a full ``PreprocessingConfig`` from JSON."""
    target = Path(path)
    if not target.is_file():
        raise DatasetError(f"preprocessing config not found: {target}")
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise DatasetError(f"invalid preprocessing config {target}: {exc}") from exc
    try:
        return PreprocessingConfig.model_validate(payload)
    except ValidationError as exc:
        raise DatasetError(f"invalid preprocessing config {target}: {exc}") from exc


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="SentinelAI X defensive dataset ingestion and preprocessing."
    )
    parser.add_argument("--source", choices=("synthetic", "jsonl"), default="synthetic")
    parser.add_argument("--input", type=Path, help="local JSONL path for --source jsonl")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--config",
        type=Path,
        help="Optional JSON PreprocessingConfig; explicit CLI flags override it.",
    )
    parser.add_argument("--dataset-id", default="synthetic-security-events")
    parser.add_argument("--version", default="1.0.0")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--split-strategy",
        choices=("stratified", "group_stratified", "temporal", "group_temporal"),
        default="group_stratified",
    )
    parser.add_argument("--purpose", choices=tuple(item.value for item in Purpose), default="training")
    parser.add_argument("--license-id", help="required for --source jsonl")
    parser.add_argument("--license-uri")
    parser.add_argument("--source-name")
    parser.add_argument("--source-id", default="local-jsonl")
    parser.add_argument(
        "--source-type",
        choices=("public_benchmark", "abstract_event_metadata", "internal_redacted"),
        default="abstract_event_metadata",
    )
    parser.add_argument("--redistribution-allowed", action="store_true")
    parser.add_argument("--commercial-use-allowed", action="store_true")
    parser.add_argument("--include-text", action="store_true")
    parser.add_argument("--no-features", action="store_true")
    parser.add_argument("--allow-group-overlap", action="store_true")
    parser.add_argument("--allow-temporal-overlap", action="store_true")
    parser.add_argument("--min-records", type=int, default=6)
    args = parser.parse_args(argv)

    if args.source == "jsonl":
        if not args.input:
            parser.error("--input is required for --source jsonl")
        if not args.license_id:
            parser.error("--license-id is required for --source jsonl")
        source: DatasetSource = build_local_jsonl_source(
            args.input,
            license_id=args.license_id,
            license_uri=args.license_uri,
            source_name=args.source_name,
            source_id=args.source_id,
            source_type=args.source_type,
            redistribution_allowed=args.redistribution_allowed,
            commercial_use_allowed=args.commercial_use_allowed,
        )
    else:
        source = SyntheticSecurityEventSource()

    base_config = (
        load_preprocessing_config(args.config)
        if args.config is not None
        else PreprocessingConfig()
    )
    defaults = {action.dest: action.default for action in parser._actions}

    def _explicit(name: str, fallback: Any) -> Any:
        value = getattr(args, name)
        return value if value != defaults.get(name) else fallback

    include_text = bool(
        _explicit("include_text", base_config.redistribute)
    )
    config_payload = base_config.model_dump(mode="json")
    config_payload.update(
        {
            "dataset_id": _explicit("dataset_id", base_config.dataset_id),
            "dataset_version": _explicit("version", base_config.dataset_version),
            "seed": _explicit("seed", base_config.seed),
            "split_strategy": _explicit(
                "split_strategy", base_config.split_strategy
            ),
            "purpose": _explicit("purpose", base_config.purpose.value),
            "redistribute": include_text,
            "allow_group_overlap": bool(
                _explicit(
                    "allow_group_overlap", base_config.allow_group_overlap
                )
            ),
            "allow_temporal_overlap": bool(
                _explicit(
                    "allow_temporal_overlap", base_config.allow_temporal_overlap
                )
            ),
            "min_records": _explicit("min_records", base_config.min_records),
        }
    )
    config = PreprocessingConfig.model_validate(config_payload)
    result = PreprocessingPipeline(config).run(source)
    bundle = write_bundle(
        args.output,
        manifest=result.manifest,
        splits=result.splits,
        quality=result.quality,
        include_text=include_text,
        include_features=not args.no_features,
    )
    version_info = dataset_version_info(result)
    print(
        json.dumps(
            {
                "output": str(bundle.directory),
                "content_hash": result.manifest.content_hash,
                "record_count": result.manifest.record_count,
                "split_counts": dict(result.manifest.split_counts),
                "leakage_clean": result.leakage.clean,
                "duplicates_removed": result.counters.duplicates_removed,
                "redactions": result.counters.redactions,
                "quality_report": str(bundle.directory / "quality_report.md"),
                "dataset_version": version_info,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
