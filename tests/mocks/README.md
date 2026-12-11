# tests/mocks — deterministic mock services

Test doubles for every service boundary the acceptance suite touches.
**These are not production adapters.** Every module declares
`PRODUCTION_READY = False`; `contract_check.py` enforces that declaration
and scans production trees for illegal imports.

## Services (15)

| Module | Service | Canonical method |
|---|---|---|
| `mock_backend.py` | `MockBackendServices` — gateway port facade | `gateway_request(...)` |
| `mock_identity.py` | `MockIdentityService` | `verify(credential_ref=...)` |
| `mock_authorization.py` | `MockAuthorizationService` | `authorize(...)` |
| `mock_approval.py` | `MockApprovalService` | `request/decide/consume` |
| `mock_mcp.py` | `MockMcpGateway` (+ `MockTool`) | `invoke(...)` |
| `mock_inference.py` | `MockInferenceService` | `infer(request)` |
| `mock_behavioral.py` | `MockBehavioralService` | `assess(agent_ref=...)` |
| `mock_graph.py` | `MockGraphService` | `assess(organization_id=...)` |
| `mock_xai.py` | `MockXaiService` | `explain(prediction_ref=...)` |
| `mock_rag.py` | `MockRagService` | `retrieve(organization_id=..., query=...)` |
| `mock_privacy.py` | `MockPrivacyService` | `assess(organization_id=...)` |
| `mock_vector_db.py` | `MockVectorStore` | `upsert/query` |
| `mock_events.py` | `MockEventBus` | `publish/subscribe` |
| `mock_simulation.py` | `MockSimulationService` | `submit/get` |
| `mock_monitoring.py` | `MockMonitoringService` | `health(...)` |

## Configurable outcomes

Every service accepts `outcome=` per call and `default_outcome=` at
construction (`tests/mocks/outcomes.py`):

`success` · `validation_failure` · `authorization_denied` · `missing_data`
· `unavailable_dependency` · `timeout` · `expired_session` ·
`revoked_permission` · `uncertain`

- `validation_failure`, `unavailable_dependency`, `timeout` raise
  `MockServiceError` (transport-level failure).
- All other outcomes produce typed results carrying `outcome`,
  `service`, `synthetic=True` — assertions are uniform.
- Denial-family outcomes map to each service's natural denial result
  (deny decision, unauthenticated principal, failed job, empty hits…).

## Honesty rules

- Mocks never conceal missing production implementations: they live only
  under `tests/`, declare `PRODUCTION_READY = False`, and no production
  module may import them (`contract_check.assert_no_production_imports`).
- Prefer owner-provided mocks inside owner suites; these doubles exist for
  cross-project contract-shape tests only.
- Deterministic: same inputs → same outputs. No wall-clock, no randomness,
  no network, no credentials.

## Contract validation

`contract_check.validate_result(result, expected_service=...)` verifies
the shared result metadata. `tests/unit/test_mock_contracts.py` runs the
full service × outcome matrix (15 services × 9 outcomes) on every suite run.
