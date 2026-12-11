"""Contract validation for mock service responses.

Every mock result must carry the shared metadata fields (``service``,
``outcome``, ``synthetic=True``) so tests can uniformly assert behavior.
This module validates that contract mechanically — it does NOT validate
against the production pydantic schemas (those belong to the contract
owner's gate); it guarantees mocks are identifiable, labeled, and honest
about their outcome.

Mocks must never conceal missing production implementations: every mock
module declares ``PRODUCTION_READY = False`` and this validator asserts it.
"""

from __future__ import annotations

import importlib
import pkgutil
from dataclasses import fields, is_dataclass

from . import outcomes
from .outcomes import MockOutcome, MockResult

MOCKS_PACKAGE = "mocks"


def iter_mock_modules() -> list[str]:
    """All mock service module names under tests/mocks/ (excluding helpers)."""
    import mocks

    return [
        m.name
        for m in pkgutil.iter_modules(mocks.__path__)
        if m.name.startswith("mock_")
    ]


def service_classes() -> list[type]:
    """All OutcomeMixin subclasses defined in mock modules."""
    found: list[type] = []
    for name in iter_mock_modules():
        module = importlib.import_module(f"{MOCKS_PACKAGE}.{name}")
        for attr in vars(module).values():
            if (
                isinstance(attr, type)
                and issubclass(attr, outcomes.OutcomeMixin)
                and attr is not outcomes.OutcomeMixin
                and attr.__module__ == module.__name__
            ):
                found.append(attr)
    return found


def validate_result(result: object, *, expected_service: str | None = None) -> list[str]:
    """Return a list of contract violations for a mock result (empty = ok)."""
    violations: list[str] = []
    if not is_dataclass(result):
        return [f"{type(result).__name__} is not a dataclass result"]
    names = {f.name for f in fields(result)}
    for required in ("service", "outcome", "synthetic"):
        if required not in names:
            violations.append(f"missing field '{required}'")
    if "synthetic" in names and getattr(result, "synthetic", None) is not True:
        violations.append("synthetic flag is not True — mocks must be labeled")
    if "service" in names and expected_service and getattr(result, "service") != expected_service:
        violations.append(
            f"service mismatch: {getattr(result, 'service')!r} != {expected_service!r}"
        )
    if "outcome" in names:
        outcome = getattr(result, "outcome")
        if not isinstance(outcome, MockOutcome):
            violations.append(f"outcome is not a MockOutcome: {outcome!r}")
    return violations


def assert_production_not_ready() -> list[str]:
    """Every mock module must explicitly declare it is not production."""
    violations = []
    for name in iter_mock_modules():
        module = importlib.import_module(f"{MOCKS_PACKAGE}.{name}")
        marker = getattr(module, "PRODUCTION_READY", None)
        if marker is not False:
            violations.append(
                f"mocks.{name} does not declare PRODUCTION_READY = False"
            )
    return violations


def assert_no_production_imports() -> list[str]:
    """No production service tree may import the test mocks."""
    import pathlib

    repo_root = pathlib.Path(__file__).resolve().parents[2]
    prod_dirs = ["backend", "security", "ml_engine", "knowledge_security",
                 "digital_twin", "integration", "frontend/src"]
    violations = []
    needles = ("tests.mocks", "from mocks", "import mocks")
    for d in prod_dirs:
        base = repo_root / d
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            if path.suffix not in {".py", ".ts", ".tsx"} or "__pycache__" in path.parts:
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for needle in needles:
                if needle in text:
                    violations.append(f"{path.relative_to(repo_root)} imports test mocks")
    return violations
