# tests/privacy — privacy & data-minimization checks

Cross-project privacy invariants:

- Event/log payloads carry metadata and opaque references only — no raw
  prompts, document bodies, or credentials on the wire.
- Redaction outcomes keep residual-entity rate at zero on synthetic PII
  fixtures (`LicenseRef-SentinelAI-Synthetic-1.0`).
- Tenant isolation holds across vector store, events, and audit queries.

Owner suites (`knowledge_security/tests/`, `security/tests/`) cover the
implementations. These tests validate the *contract consumers can rely
on* (e.g. `extra="forbid"` event envelopes rejecting payload fields —
see `tests/api_contract/test_event_envelope_contract.py`).

Marker: `privacy`. Run: `python -m pytest tests/privacy -m privacy`.
