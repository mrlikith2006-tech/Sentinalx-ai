"""Import-safe experiment tracking with a deterministic local fallback.

MLflow is optional. When it is installed and requested, runs are logged to the
configured tracking URI. When it is unavailable, the tracker records the same
parameters, metrics and artifacts as append-only JSON/JSONL files under the run
directory so a result is never silently lost.

The local backend is the reproducibility baseline: it requires no network,
server or database and is suitable for offline development and CI.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import socket
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any, Self

from ml_engine.training.profiles import TrackingBackend
from ml_engine.training.schema import canonical_json

TRACKING_SCHEMA_VERSION = "1.0.0"
_PACKAGES = (
    "pydantic",
    "numpy",
    "scipy",
    "scikit-learn",
    "skops",
    "torch",
    "psutil",
    "mlflow",
    "optuna",
)


class TrackingError(RuntimeError):
    """Experiment tracking could not be initialized or written."""


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _jsonable(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(_jsonable(value), indent=2, sort_keys=True, ensure_ascii=False)
        + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _append_jsonl(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            json.dumps(_jsonable(value), sort_keys=True, ensure_ascii=False) + "\n"
        )


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return "sha256:" + digest.hexdigest()


def _flatten(prefix: str, value: Any, output: dict[str, Any]) -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            child = f"{prefix}.{key}" if prefix else str(key)
            _flatten(child, item, output)
        return
    if isinstance(value, (list, tuple)):
        output[prefix] = json.dumps(_jsonable(value), sort_keys=True)
        return
    output[prefix] = value


def flatten_mapping(values: Mapping[str, Any]) -> dict[str, Any]:
    """Flatten nested mappings into dotted keys for metric/param logging."""
    output: dict[str, Any] = {}
    for key, value in values.items():
        _flatten(str(key), value, output)
    return output


def collect_software_versions() -> dict[str, Any]:
    """Record Python, package and source-control versions for a run."""
    versions: dict[str, Any] = {
        "python": sys.version.split()[0],
        "python_implementation": platform.python_implementation(),
        "platform": platform.platform(),
    }
    for package in _PACKAGES:
        try:
            versions[package] = version(package)
        except PackageNotFoundError:
            versions[package] = "not-installed"
    repo_root = Path(__file__).resolve().parents[2]
    try:
        import subprocess

        completed = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        versions["git_commit"] = (
            completed.stdout.strip() if completed.returncode == 0 else ""
        )
        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        versions["git_dirty"] = (
            "true" if status.returncode == 0 and status.stdout.strip() else "false"
        )
    except (OSError, subprocess.SubprocessError):
        versions["git_commit"] = ""
        versions["git_dirty"] = "unknown"
    return versions


def collect_hardware() -> dict[str, Any]:
    """Record host hardware and optional CUDA visibility without claiming GPU use."""
    hardware: dict[str, Any] = {
        "hostname": socket.gethostname(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "cpu_count": os.cpu_count(),
        "gpu_available": False,
        "gpu_devices": [],
        "gpu_backend": None,
        "notes": [],
    }
    try:
        import psutil

        hardware["cpu_count_logical"] = psutil.cpu_count(logical=True)
        hardware["cpu_count_physical"] = psutil.cpu_count(logical=False)
        memory = psutil.virtual_memory()
        hardware["total_memory_mb"] = round(memory.total / (1024 * 1024), 2)
        hardware["available_memory_mb"] = round(memory.available / (1024 * 1024), 2)
    except Exception:  # noqa: BLE001 - optional dependency
        hardware["total_memory_mb"] = None
        hardware["available_memory_mb"] = None
    try:
        import torch

        hardware["gpu_backend"] = "torch"
        if torch.cuda.is_available():
            hardware["gpu_available"] = True
            hardware["gpu_devices"] = [
                {
                    "index": index,
                    "name": torch.cuda.get_device_name(index),
                    "capability": list(torch.cuda.get_device_capability(index)),
                }
                for index in range(torch.cuda.device_count())
            ]
    except Exception as exc:  # noqa: BLE001 - optional dependency or driver issue
        hardware["gpu_backend"] = "torch"
        hardware["notes"].append(f"CUDA probe failed: {type(exc).__name__}")
    return hardware


def _mlflow_available() -> bool:
    try:
        import importlib.util

        return importlib.util.find_spec("mlflow") is not None
    except (ImportError, ValueError):
        return False


class ExperimentTracker:
    """A small tracking facade over MLflow or deterministic local JSON files."""

    def __init__(
        self,
        *,
        directory: Path,
        backend: TrackingBackend,
        experiment_name: str,
        run_id: str,
        tracking_uri: str | None = None,
        mlflow_run_id: str | None = None,
        fallback_reason: str | None = None,
    ) -> None:
        self.directory = directory
        self.backend = backend
        self.experiment_name = experiment_name
        self.run_id = run_id
        self.tracking_uri = tracking_uri
        self.mlflow_run_id = mlflow_run_id
        self.fallback_reason = fallback_reason
        self.started_at: str | None = None
        self.ended_at: str | None = None
        self.status = "CREATED"
        self._params: dict[str, Any] = {}
        self._tags: dict[str, str] = {}
        self._metrics: list[dict[str, Any]] = []
        self._artifacts: list[dict[str, Any]] = []
        self._mlflow: Any = None
        self._mlflow_active = False

    @classmethod
    def create(
        cls,
        directory: str | Path,
        *,
        backend: TrackingBackend | str = TrackingBackend.AUTO,
        experiment_name: str = "sentinelai-x-training",
        run_id: str,
        tracking_uri: str | None = None,
        mlflow_run_id: str | None = None,
    ) -> ExperimentTracker:
        resolved = TrackingBackend(backend)
        directory_path = Path(directory)
        directory_path.mkdir(parents=True, exist_ok=True)
        if resolved is TrackingBackend.AUTO:
            if _mlflow_available():
                return cls(
                    directory=directory_path,
                    backend=TrackingBackend.MLFLOW,
                    experiment_name=experiment_name,
                    run_id=run_id,
                    tracking_uri=tracking_uri,
                    mlflow_run_id=mlflow_run_id,
                )
            return cls(
                directory=directory_path,
                backend=TrackingBackend.LOCAL,
                experiment_name=experiment_name,
                run_id=run_id,
                tracking_uri=tracking_uri,
                mlflow_run_id=None,
                fallback_reason=(
                    "mlflow is not installed; using deterministic local tracking"
                ),
            )
        if resolved is TrackingBackend.MLFLOW and not _mlflow_available():
            raise TrackingError(
                "MLflow tracking was requested but mlflow is not installed. "
                "Install it with `pip install mlflow` or use --tracking local."
            )
        return cls(
            directory=directory_path,
            backend=resolved,
            experiment_name=experiment_name,
            run_id=run_id,
            tracking_uri=tracking_uri,
            mlflow_run_id=mlflow_run_id,
        )

    # ------------------------------------------------------------------ lifecycle
    def start(
        self,
        *,
        params: Mapping[str, Any] | None = None,
        tags: Mapping[str, Any] | None = None,
    ) -> None:
        self.started_at = _utc_now()
        self.status = "RUNNING"
        self._tags.update({str(key): str(value) for key, value in (tags or {}).items()})
        self._tags.setdefault("run_id", self.run_id)
        self._tags.setdefault("tracking_backend", self.backend.value)
        if self.fallback_reason:
            self._tags["tracking_fallback_reason"] = self.fallback_reason
        self.log_params(params or {})
        self._write_local_state()
        if self.backend is TrackingBackend.MLFLOW:
            self._start_mlflow()

    def end(self, status: str = "FINISHED") -> None:
        self.status = status.upper()
        self.ended_at = _utc_now()
        self._write_local_state()
        if self.backend is TrackingBackend.MLFLOW and self._mlflow_active:
            try:
                self._mlflow.end_run(status=self.status)
            except Exception as exc:  # noqa: BLE001 - do not hide the run result
                self.fallback_reason = (
                    f"mlflow end_run failed: {type(exc).__name__}: {exc}"
                )
            finally:
                self._mlflow_active = False

    def __enter__(self) -> Self:
        if self.started_at is None:
            self.start()
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.end("FAILED" if exc_type is not None else "FINISHED")

    # ------------------------------------------------------------------- logging
    def log_params(self, params: Mapping[str, Any]) -> None:
        flattened = flatten_mapping(params)
        self._params.update({str(key): _jsonable(value) for key, value in flattened.items()})
        _write_json(self.directory / "params.json", self._params)
        if self.backend is TrackingBackend.MLFLOW and self._mlflow_active:
            payload = {
                key: _mlflow_param(value) for key, value in self._params.items()
            }
            self._mlflow.log_params(payload)

    def log_metrics(
        self,
        metrics: Mapping[str, Any],
        *,
        step: int | None = None,
    ) -> None:
        flattened = flatten_mapping(metrics)
        numeric = {
            key: float(value)
            for key, value in flattened.items()
            if isinstance(value, (int, float)) and not isinstance(value, bool)
        }
        record = {
            "timestamp": _utc_now(),
            "step": step,
            "metrics": numeric,
            "values": {key: _jsonable(value) for key, value in flattened.items()},
        }
        self._metrics.append(record)
        _append_jsonl(self.directory / "metrics.jsonl", record)
        if self.backend is TrackingBackend.MLFLOW and self._mlflow_active and numeric:
            self._mlflow.log_metrics(numeric, step=step)

    def log_artifact(
        self,
        path: str | Path,
        *,
        artifact_path: str | None = None,
    ) -> None:
        target = Path(path)
        if not target.exists():
            raise TrackingError(f"artifact does not exist: {target}")
        entries: list[dict[str, Any]] = []
        if target.is_file():
            entries.append(
                {
                    "path": str(target),
                    "artifact_path": artifact_path or target.name,
                    "sha256": _sha256_file(target),
                    "size_bytes": target.stat().st_size,
                }
            )
        else:
            for item in sorted(target.rglob("*")):
                if not item.is_file():
                    continue
                relative = item.relative_to(target).as_posix()
                entries.append(
                    {
                        "path": str(item),
                        "artifact_path": (
                            f"{artifact_path}/{relative}"
                            if artifact_path
                            else relative
                        ),
                        "sha256": _sha256_file(item),
                        "size_bytes": item.stat().st_size,
                    }
                )
        for entry in entries:
            entry["logged_at"] = _utc_now()
            self._artifacts.append(entry)
            _append_jsonl(self.directory / "artifacts.jsonl", entry)
        if self.backend is TrackingBackend.MLFLOW and self._mlflow_active:
            if target.is_dir():
                self._mlflow.log_artifacts(
                    str(target), artifact_path=artifact_path or target.name
                )
            else:
                self._mlflow.log_artifact(
                    str(target), artifact_path=artifact_path
                )

    def set_tags(self, tags: Mapping[str, Any]) -> None:
        self._tags.update({str(key): str(value) for key, value in tags.items()})
        _write_json(self.directory / "tags.json", self._tags)
        if self.backend is TrackingBackend.MLFLOW and self._mlflow_active:
            self._mlflow.set_tags({str(key): str(value) for key, value in tags.items()})

    def log_dict(self, name: str, value: Mapping[str, Any]) -> None:
        target = self.directory / "logged" / name
        if target.suffix != ".json":
            target = target.with_suffix(".json")
        _write_json(target, value)
        self.log_artifact(target, artifact_path="logged")

    # -------------------------------------------------------------------- state
    def to_dict(self) -> dict[str, Any]:
        return {
            "tracking_schema_version": TRACKING_SCHEMA_VERSION,
            "backend": self.backend.value,
            "experiment_name": self.experiment_name,
            "run_id": self.run_id,
            "mlflow_run_id": self.mlflow_run_id,
            "tracking_uri": self.tracking_uri,
            "fallback_reason": self.fallback_reason,
            "status": self.status,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "params": _jsonable(self._params),
            "tags": dict(self._tags),
            "metrics": _jsonable(self._metrics),
            "artifacts": _jsonable(self._artifacts),
        }

    def _write_local_state(self) -> None:
        _write_json(self.directory / "run.json", self.to_dict())
        _write_json(self.directory / "tags.json", self._tags)

    def _start_mlflow(self) -> None:
        try:
            import mlflow

            self._mlflow = mlflow
            if self.tracking_uri:
                mlflow.set_tracking_uri(self.tracking_uri)
            mlflow.set_experiment(self.experiment_name)
            if self.mlflow_run_id:
                active = mlflow.start_run(run_id=self.mlflow_run_id)
            else:
                active = mlflow.start_run(
                    run_name=self.run_id,
                    tags={**self._tags, "run_id": self.run_id},
                )
                self.mlflow_run_id = active.info.run_id
            self._mlflow_active = True
            self._write_local_state()
            if self._params:
                mlflow.log_params(
                    {key: _mlflow_param(value) for key, value in self._params.items()}
                )
            if self._tags:
                mlflow.set_tags(self._tags)
        except Exception as exc:  # noqa: BLE001 - fall back to local files
            self._mlflow_active = False
            self.backend = TrackingBackend.LOCAL
            self.fallback_reason = (
                f"mlflow initialization failed: {type(exc).__name__}: {exc}; "
                "local tracking retained"
            )
            self._tags["tracking_fallback_reason"] = self.fallback_reason
            self._write_local_state()


def _mlflow_param(value: Any) -> str:
    if isinstance(value, str):
        text = value
    else:
        text = json.dumps(_jsonable(value), sort_keys=True)
    return text[:5_000]


def tracker_summary(tracker: ExperimentTracker) -> dict[str, Any]:
    return {
        "backend": tracker.backend.value,
        "experiment_name": tracker.experiment_name,
        "run_id": tracker.run_id,
        "mlflow_run_id": tracker.mlflow_run_id,
        "tracking_uri": tracker.tracking_uri,
        "fallback_reason": tracker.fallback_reason,
        "status": tracker.status,
        "started_at": tracker.started_at,
        "ended_at": tracker.ended_at,
        "params_logged": len(tracker._params),
        "metric_records": len(tracker._metrics),
        "artifact_records": len(tracker._artifacts),
    }


def merge_tracking_metadata(
    base: Mapping[str, Any],
    tracker: ExperimentTracker,
) -> dict[str, Any]:
    """Attach tracker state to a run metadata document."""
    return {
        **dict(base),
        "tracking": tracker_summary(tracker),
    }


def stable_tracking_seed(seed: int, *parts: str) -> int:
    """Derive a tracker-independent seed without touching global RNG state."""
    material = "\x1f".join((str(seed), *parts)).encode("utf-8")
    return int.from_bytes(hashlib.blake2b(material, digest_size=4).digest(), "big")


def json_digest(value: Any) -> str:
    return "sha256:" + hashlib.sha256(canonical_json(_jsonable(value))).hexdigest()
