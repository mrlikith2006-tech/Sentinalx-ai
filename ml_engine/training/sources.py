"""Local-only dataset ingestion adapters.

No adapter in this module downloads URLs, follows remote references or parses
untrusted archives. Callers obtain an approved local file (or the bundled
synthetic generator) and provide provenance and licence metadata explicitly.
"""
from __future__ import annotations

import csv
import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from ml_engine.training.schema import DatasetSchemaError, SourceMetadata


class IngestionError(DatasetSchemaError):
    """A source could not be read or did not match its declared shape."""


@runtime_checkable
class DatasetSource(Protocol):
    """Read-only ingestion boundary.

    Implementations must yield JSON-compatible mappings in the canonical field
    names (or map them before yielding). They must not mutate source files.
    """

    @property
    def metadata(self) -> SourceMetadata: ...

    def iter_records(self) -> Iterator[Mapping[str, Any]]: ...


@dataclass(frozen=True)
class InMemoryDatasetSource:
    """Deterministic adapter for tests, fixtures and already-approved rows."""

    metadata: SourceMetadata
    records: tuple[Mapping[str, Any], ...]

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "records",
            tuple(dict(record) for record in self.records),
        )

    def iter_records(self) -> Iterator[Mapping[str, Any]]:
        yield from self.records


class JsonlDatasetSource:
    """One JSON object per UTF-8 line; blank lines are ignored."""

    def __init__(
        self,
        path: str | Path,
        metadata: SourceMetadata,
        *,
        encoding: str = "utf-8",
    ) -> None:
        self.path = Path(path)
        self.metadata = metadata
        self.encoding = encoding
        if not self.path.is_file():
            raise IngestionError(f"dataset file not found: {self.path}")

    def iter_records(self) -> Iterator[Mapping[str, Any]]:
        with self.path.open("r", encoding=self.encoding) as handle:
            for line_number, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                try:
                    value = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise IngestionError(
                        f"{self.path.name}:{line_number}: invalid JSON: {exc.msg}"
                    ) from exc
                if not isinstance(value, dict):
                    raise IngestionError(
                        f"{self.path.name}:{line_number}: expected a JSON object"
                    )
                yield value


class CsvDatasetSource:
    """Local CSV adapter with an explicit canonical-to-column mapping.

    ``field_map`` maps canonical fields (for example ``text``) to source column
    names. Unmapped canonical fields fall back to a column with the same name.
    """

    def __init__(
        self,
        path: str | Path,
        metadata: SourceMetadata,
        *,
        field_map: Mapping[str, str] | None = None,
        delimiter: str = ",",
        encoding: str = "utf-8",
    ) -> None:
        self.path = Path(path)
        self.metadata = metadata
        self.field_map = dict(field_map or {})
        self.delimiter = delimiter
        self.encoding = encoding
        if not self.path.is_file():
            raise IngestionError(f"dataset file not found: {self.path}")

    def iter_records(self) -> Iterator[Mapping[str, Any]]:
        with self.path.open("r", encoding=self.encoding, newline="") as handle:
            reader = csv.DictReader(handle, delimiter=self.delimiter)
            if reader.fieldnames is None:
                raise IngestionError(f"{self.path.name}: missing CSV header")
            for column in self.field_map.values():
                if column not in reader.fieldnames:
                    raise IngestionError(
                        f"{self.path.name}: mapped column {column!r} is missing"
                    )
            for row_number, row in enumerate(reader, start=2):
                try:
                    yield {
                        canonical: row.get(self.field_map.get(canonical, canonical))
                        for canonical in (
                            "record_id",
                            "text",
                            "label",
                            "group_id",
                            "event_time",
                            "metadata",
                            "source_id",
                        )
                    }
                except Exception as exc:  # pragma: no cover - defensive boundary
                    raise IngestionError(
                        f"{self.path.name}:{row_number}: could not read row"
                    ) from exc


def read_all(source: DatasetSource) -> tuple[SourceMetadata, tuple[Mapping[str, Any], ...]]:
    """Materialize a bounded source for validation and deterministic statistics."""
    return source.metadata, tuple(source.iter_records())
