# DeepSeek V4 Flash — ML — contract 1.0.0

**Ownership:** ml_engine/. Provide model inference for defensive signals, behavior and graph findings, adaptive candidate evaluation and decision explanations.

| Contract ID | Responsibility and acceptance check |
|---|---|
| ml-assessment | Security port returns Check after inference. An invalid/missing result blocks protected processing; a permissive check cannot authorize it. |
| risk-signals | Produce calibrated-or-explicitly-experimental threat, behavior and graph observations with scale, confidence, timestamp and availability. Verify stale and absent inputs reduce coverage. |
| behavior | Submit agent_ref and evidence_ref within the verified organization. Accepted receipt contains an operation ID; test behavior evidence cannot be read cross-tenant. |
| graph | Submit graph_ref and evidence_ref. Reject out-of-scope graph references before graph traversal. |
| adaptive-review | Submit candidate and evaluation references for review. Return needs_review or unavailable when not reviewed; never promote a model or change gateway thresholds through this port. |
| explainability | Submit decision_id and evidence_ref. Preserve attribution and model/version provenance in owner-side evidence; a generated explanation cannot revise a decision. |

## Dependencies, security and readiness

Depends on scoped sessions/agent references, model registry metadata, synthetic evaluation evidence and the backend runtime Task → Finding contract. Threat, behavior and graph inputs may arrive independently. Preserve unavailable rather than fabricating a low score. Security, graph, behavior and explanation runtime roles start as MockUnavailableAgent. Local training, inference foundations and adaptive experiments are implemented; production rollout and integration remain pending.

## Bound specifications

The [exchange catalog](../../backend/contracts/v1/examples.json) pairs each ID above with named input/output schemas and synthetic requests and responses. The assigned [protocol profiles](../../backend/contracts/v1/README.md) define transport, errors, deadlines and security behavior. The [dependency and readiness matrices](matrices_v1.md) identify missing implementations. For a missing domain adapter expect 501 only after successful access checks; an unavailable mandatory gateway adapter fails closed. Examples and stand-ins must be labeled synthetic. Breaking changes follow the v1 approval and parallel-version process in the contract index.


## Proposed v0.3.0 review handoff

Phase 3 is BLOCKED / INCOMPLETE. The completed test run reports 346 passes and 4 failures; application statement coverage excluding tests is 75.44%. Standalone behavioral fingerprinting remains empty. See [completion report](PHASE_3_COMPLETION_REPORT.md) for all 30 requested review areas, owner handoff specifications, measured results and remaining acceptance gates. Phase 4 has not started. Claude Code exclusively owns final integration.
