"""Lazy access to the optional PyTorch/Transformers runtime.

The configuration, catalogue, dataset adapter, metrics and artifact
verification paths must remain importable without PyTorch. Heavy imports are
therefore performed only when a model is actually loaded or trained.
"""
from __future__ import annotations

import importlib.util
import platform
import sys
from importlib.metadata import PackageNotFoundError, version
from typing import Any

INSTALL_HINT = (
    "Install the optional transformer runtime with "
    "`python -m pip install -r ml_engine/requirements-transformer.txt` "
    "and a CPU PyTorch wheel from https://download.pytorch.org/whl/cpu."
)


class TransformerDependencyError(RuntimeError):
    """A required optional runtime package is unavailable or unusable."""


def is_available() -> bool:
    """Return whether the core transformer packages can be imported."""
    return all(
        importlib.util.find_spec(name) is not None
        for name in ("torch", "transformers", "safetensors")
    )


def require_transformer_runtime() -> tuple[Any, Any]:
    """Import and return ``(torch, transformers)`` or raise a clear error."""
    missing = [
        name
        for name in ("torch", "transformers", "safetensors")
        if importlib.util.find_spec(name) is None
    ]
    if missing:
        raise TransformerDependencyError(
            "Missing optional packages: " + ", ".join(sorted(missing)) + ". " + INSTALL_HINT
        )
    try:
        import torch  # type: ignore[import-not-found]
        import transformers  # type: ignore[import-not-found]
    except Exception as exc:  # pragma: no cover - host-specific native failure
        raise TransformerDependencyError(
            f"Transformer runtime could not be imported: {type(exc).__name__}: {exc}. "
            + INSTALL_HINT
        ) from exc
    return torch, transformers


def require_peft() -> Any:
    if importlib.util.find_spec("peft") is None:
        raise TransformerDependencyError(
            "LoRA tuning requires the optional `peft` package. " + INSTALL_HINT
        )
    try:
        import peft  # type: ignore[import-not-found]
    except Exception as exc:  # pragma: no cover
        raise TransformerDependencyError(
            f"peft could not be imported: {type(exc).__name__}: {exc}"
        ) from exc
    return peft


def resolve_device(requested: str) -> str:
    """Resolve ``auto|cpu|cuda`` and fail explicitly if CUDA is unavailable."""
    torch, _ = require_transformer_runtime()
    normalized = requested.lower()
    if normalized == "cuda":
        if not torch.cuda.is_available():
            raise TransformerDependencyError(
                "CUDA was requested but torch.cuda.is_available() is false"
            )
        return "cuda"
    if normalized == "cpu":
        return "cpu"
    if normalized != "auto":
        raise ValueError("device must be one of auto, cpu or cuda")
    return "cuda" if torch.cuda.is_available() else "cpu"


def set_seed(seed: int) -> None:
    torch, _ = require_transformer_runtime()
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def runtime_versions(include_optional: bool = True) -> dict[str, str]:
    packages = (
        "torch",
        "transformers",
        "safetensors",
        "tokenizers",
        "sentencepiece",
        "peft",
        "accelerate",
        "numpy",
        "scipy",
        "pydantic",
    )
    values: dict[str, str] = {}
    for name in packages:
        if not include_optional and name in {"peft", "accelerate", "sentencepiece"}:
            continue
        try:
            values[name] = version(name)
        except PackageNotFoundError:
            values[name] = "not-installed"
    values["python"] = sys.version.split()[0]
    values["platform"] = platform.platform()
    return values
