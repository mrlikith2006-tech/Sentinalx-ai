# Central privacy protection engine

`privacy/privacy_engine.py` coordinates the Phase 4 privacy boundary: PII
detection (`pii_detector`), classification against
`security/policies/privacy_policy.yaml`, redaction (`data_redactor`),
purpose binding, risk observation for the central risk contract, review
routing, history, events and health. It is evidence for independent policy —
it contains no authorization semantics and never grants processing permission.

## Flow

`PrivacyRequest` (request_id, agent_ref, purpose, 1–32 items, mode
`assess`|`redact`) → identity binding → per-item detect → classify →
(optional) redact → purpose check → outcome → risk → recommendations →
metadata-only event + bounded history.

## Classifications and outcomes

- **Classifications**: PUBLIC, INTERNAL, CONFIDENTIAL, RESTRICTED, UNKNOWN.
  Item class = max(declared class, policy handling floors of detected entity
  data classes). Undeclared + no detections → UNKNOWN (fail closed).
- **Outcomes**: NO_SENSITIVE_DATA_DETECTED, REDACTION_REQUIRED,
  HUMAN_REVIEW_REQUIRED (low-confidence or residual entities),
  PROCESSING_RESTRICTED (credentials/never-store classes or purpose denied),
  UNKNOWN (service failure, timeout, identity failure, undeclared input).

Purpose checks use `PrivacyPolicyView` over `privacy_policy.yaml`: unknown
purposes and UNKNOWN classifications fail closed; `restricted_pii` resolves to
RESTRICTED via `deny_by_default`, so restricted data is denied for
inference/retrieval/audit/export unless a deployment policy explicitly allows
it — redaction mode still reports PROCESSING_RESTRICTED for restricted input
because the *input* class governs.

## Risk bridge

`risk_observation()` emits an `Observation` (percent scale) consumable as
`Signals.privacy` in `backend.core.risk_engine`; `central_risk()` scores it
through the shared `score()` function — privacy evidence feeds Codex Astra's
aggregate contract without duplicating it. The privacy factor is a documented
heuristic, not a calibrated probability.

## Safety properties

- Detector/redactor/policy/identity failures → UNKNOWN or
  PROCESSING_RESTRICTED; protected processing is never silently approved.
- Reports, events, explanations and exceptions carry hashes, counts, classes,
  codes and versions only.
- `EngineConfig` is versioned; `activate()` requires an independent
  `ConfigReviewer` approval of the exact previous/proposed pair (same pattern
  as `RiskEngine.activate`).
- Bounded in-memory history (default 256) scoped by organization;
  `health()` reports healthy/degraded/unavailable from consecutive failures.
- `assess_batch` isolates per-request failures; batch cap 64.

## Tests

`tests/test_privacy_engine.py` — 20 tests covering all five outcomes, purpose
binding, redact-mode metadata, review flagging, failure fail-closed behavior,
identity binding, history isolation, batch, risk bridge, config review gating,
health degradation and no-value-in-metadata invariants.
