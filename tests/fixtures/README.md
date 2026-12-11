# tests/fixtures — synthetic data builders

Pure functions returning plain dicts in the *shape* of service contracts.
No I/O, no randomness, no real data. Every record carries `synthetic: True`
and (where applicable) `license: LicenseRef-SentinelAI-Synthetic-1.0`.

## Modules

| Module | Builders |
|---|---|
| `synthetic.py` | `make_organization`, `make_user`, `make_virtual_agent`, `make_agent_identity`, `make_agent_permissions`, `make_agent_session`, `make_security_policy`, `make_approval_request`, `make_document`, `make_knowledge_document`, `make_audit_record`, `make_security_event` |
| `assessments.py` | `make_risk_assessment`, `make_behavioral_assessment`, `make_graph_assessment`, `make_model_prediction`, `make_model_explanation`, `make_vector_result`, `make_privacy_assessment`, `make_redaction_result` |
| `research.py` | `make_simulation_config`, `make_benchmark_result`, `make_experiment_metadata` |

## Invariants (enforced by `tests/unit/test_fixture_consistency.py`)

- **Deterministic** — same call, same output. IDs default to a stable
  UUID derived from the builder name (`_default_uuid`); timestamps use a
  fixed synthetic epoch (2026-01-01 UTC). Pass explicit IDs/seeds for
  multiple distinct instances.
- **Synthetic** — `synthetic: True` on every record; fictional domains
  (`example.com`), opaque credential *references* only (never key material),
  placeholder content strings.
- **Metadata-only events** — `make_security_event` has no payload/prompt/
  content fields, matching the frozen event contract.
- **Advisory assessments** — risk/behavioral/graph/model outputs carry
  `advisory_only: True`; they are evidence, never authorization inputs.

## Usage

```python
from fixtures.synthetic import make_organization, make_agent_identity
from fixtures.assessments import make_risk_assessment

org = make_organization()                       # deterministic default id
agent = make_agent_identity(org_id=uuid.UUID(org["organization_id"]))
risk = make_risk_assessment(subject_ref=agent["agent_ref"])
```

Conftest shortcuts: `synthetic_org`, `synthetic_agent`,
`synthetic_document` fixtures (seed-stable via `deterministic_uuid`).
