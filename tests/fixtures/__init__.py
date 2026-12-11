"""Fixture builders — synthetic data factories for the acceptance suite.

All builders return plain dicts in the *shape* of the relevant contract.
Every record is fictional, carries ``synthetic: True`` and a license tag,
and contains no real prompts, credentials, personal data, or confidential
documents. Full schema validation remains the contract owner's gate.
"""

from . import assessments, research, synthetic

__all__ = ["synthetic", "assessments", "research"]
