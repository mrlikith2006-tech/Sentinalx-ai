"""Deterministic mock services for the centralized acceptance suite.

Every module here is a TEST DOUBLE for a service boundary port. They are
explicitly named mocks with deterministic behavior — they are NOT the
owner implementations and must never be presented as production adapters.
Where an owner already ships a mock (e.g. backend/core/gateway_mocks.py),
prefer it inside owner suites; these exist so cross-project tests have a
single stable surface.
"""
