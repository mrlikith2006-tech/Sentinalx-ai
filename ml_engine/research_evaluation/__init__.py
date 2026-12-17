"""Reproducible Phase 3 research evaluation harness.

This package compares the existing ML modules under a shared protocol. It does
not retrain or modify detectors; it calls their public experiment entry points,
records only measured results, and writes an evidence bundle under
``ml_engine/docs/reports/research_eval_v1``.

Every result is advisory. No experiment grants, denies or changes a
permission, and no result is a production security claim.
"""

from __future__ import annotations

__all__ = ["__version__"]

__version__ = "1.0.0"
