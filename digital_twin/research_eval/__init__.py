"""Phase 5 digital-twin research evaluation.

Composes existing Phase 4/5 components (scenario suites, benchmarks,
policy simulation, synthetic generators) into 15 reproducible experiments.
Every experiment declares its evidence class:

- ``component``: exercises real module code on synthetic data.
- ``mock``: synthetic detectors/heuristics only — NOT verified behavior.
- ``integration_deferred``: requires Claude Code's Phase 8 integration.

No fabricated measurements; metrics come only from executed code.
"""
