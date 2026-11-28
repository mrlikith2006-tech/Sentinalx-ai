# Service interface specification (proposed v1)

All APIs below are proposals because the existing OpenAPI, Python contract and event files are empty. They define seams for Phase 1; they do not claim all services exist. APIs use `/v1`, JSON, UUID request/decision identifiers, UTC RFC 3339 timestamps, and stable error envelopes. OpenAPI is the source of truth for externally reachable endpoints; Python protocols are the source of truth for in-process ports until services are independently deployed.

## Public gateway API

| Method and path | Purpose | Result |
|---|---|---|
| `GET /health/live` | Process liveness only | `200 {status}` |
| `GET /health/ready` | Required dependency readiness, no secret details | `200` or `503` |
| `POST /v1/inference` | Submit scoped generation request | `200` completed; `202` approval pending; typed 4xx/5xx errors |
| `GET /v1/decisions/{decision_id}` | Read a decision if caller is authorized for its tenant/resource | Decision metadata, never raw prompt by default |
| `POST /v1/approvals/{approval_id}/resolve` | Submit approval/denial under separate approver authorization | Updated approval status; does not itself execute the original action |
| `GET /v1/events` (WebSocket upgrade) | Subscribe to authorized notifications | Scoped event stream; recover via REST cursor |

### Inference request (conceptual Pydantic schema)

```text
InferenceRequest
  request_id: UUID | absent (gateway generates)
  model: str (logical allowlisted alias)
  input: list[Message] (role enum + content; bounded size)
  tools: list[ToolIntent] (optional, allowlisted names and typed args)
  retrieval: RetrievalRequest | absent (query + collection references)
  metadata: dict[str, scalar] (bounded, non-authoritative)
  idempotency_key: str | absent

AuthenticatedContext (constructed by middleware, not request body)
  tenant_id: UUID; subject_id: str; subject_kind: enum
  scopes: frozenset[str]; authn_method: str; session_id: str | absent
  issued_at: datetime; expires_at: datetime; request_id: UUID; trace_id: str

DecisionOutcome = allow | deny | approval_required
InferenceResponse
  decision_id: UUID; outcome: DecisionOutcome
  output: ProviderOutput | absent; reason_codes: list[str]
  policy_version: str | absent; risk_assessment: RiskSummary | absent
  citations: list[CitationRef]; created_at: datetime
```

Do not echo arbitrary metadata into logs or downstream calls. Prompt contents are excluded from decision responses and audit records by default. Schema limits, content formats and model aliases must be finalized in OpenAPI before coding.

## Internal typed ports

Python signatures are conceptual; final names live in `backend/contracts/interfaces.py`.

```python
class IdentityPort(Protocol):
    async def authenticate(self, credential: str, *, request_id: UUID) -> AuthenticatedContext: ...
    async def verify_current(self, context: AuthenticatedContext) -> VerificationResult: ...

class AuthorizationPort(Protocol):
    async def authorize(self, context: AuthenticatedContext, action: Action, resource: Resource,
                        *, deadline: datetime) -> AuthorizationDecision: ...

class RiskScoringPort(Protocol):
    async def assess(self, request: RiskRequest, *, deadline: datetime) -> RiskAssessment: ...

class RagSecurityPort(Protocol):
    async def retrieve_and_validate(self, request: RetrievalRequest, context: AuthenticatedContext,
                                    *, deadline: datetime) -> ValidatedContext: ...

class ModelProviderPort(Protocol):
    async def generate(self, request: ProviderRequest, *, deadline: datetime) -> ProviderResponse: ...

class AuditPort(Protocol):
    async def append_decision(self, record: DecisionRecord) -> None: ...

class EventPublisherPort(Protocol):
    async def append_outbox(self, event: DomainEvent) -> None: ...

class SimulationPort(Protocol):
    async def simulate(self, scenario: SyntheticScenario, policy_ref: PolicyRef) -> SimulationSummary: ...
```

`MockIdentityPort`, `MockAuthorizationPort`, `MockRiskScoringPort`, `MockRagSecurityPort`, `MockModelProviderPort`, `MockAuditPort`, and `MockEventPublisherPort` must have `Mock` in the implementation name and be configurable only for local/test profiles. Their defaults must not simulate a production allow. A mock is not a security control.

## Internal result semantics

- `AuthorizationDecision`: `outcome`, stable reason codes, policy reference/version, optional required approval scope and expiry. Unknown or invalid outcome is denial.
- `RiskAssessment`: bounded score/risk labels, model/version, explanation references, assessment time, signal status (`available|unavailable|invalid`). Score range is fixed by the owning ML contract; no score alone grants access.
- `ValidatedContext`: content segments, source/citation references, integrity status and redaction metadata. Raw source data should be minimized.
- `ProviderResponse`: content, finish reason, usage, provider/model identifiers, proposed tool intents. Tool intents require separate authorization.
- `DecisionRecord`: outcome, actor/resource/action references, policy/risk/model versions, reason codes, timestamps, request/trace IDs and minimized evidence references.

## Standard errors

```json
{"error":{"code":"authorization_denied","message":"Request not permitted","request_id":"uuid","retryable":false}}
```

Do not expose policy internals, credentials, prompts, stack traces, or downstream raw error bodies. Use stable categories: `invalid_request`, `unauthenticated`, `authorization_denied`, `approval_required`, `rate_limited`, `dependency_unavailable`, `timeout`, `conflict`, `internal_error`.

## Transport and versioning

Client-to-gateway REST is HTTPS JSON; WebSockets are authenticated and tenant scoped. Internal network transport is not selected yet; choose HTTPS/mTLS REST as the simplest baseline unless measured latency or streaming needs justify gRPC. Calls carry request/trace IDs, service identity, tenant context, deadline, and explicit schema version. Break only on a new major API version; add optional fields compatibly. Events are at-least-once and independently versioned. See `dependency_analysis.md` for library choices and `implementation_roadmap.md` for contract gates.
