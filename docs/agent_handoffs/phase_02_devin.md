# Devin — Zero Trust — contract 1.0.0

**Ownership:** security/. Implement identity verification, independent policy decisions, approval tracking, MCP review and audit integrity. Codex owns dispatch, transport and metadata persistence.

| Contract ID | Responsibility and acceptance check |
|---|---|
| identity | Verify issuer, audience, expiry, revocation and workload binding. Return Identity only for verified credentials. Reject a forged agent reference before assessments. |
| authorization | Bind Authorization to the current context, immutable request and risk evidence. A zero-score request with a denied policy must produce no provider call. |
| human-approval | Given a decision requiring review, persist an expiring request bound to subject/action/resource; return Approval.approval_ref. Pending or expired approval must never execute the action. |
| mcp | Review tool_ref and evidence_ref in the verified tenant. An accepted receipt represents review submission only. Do not execute a tool through this interface. |
| audit | Consume SecurityEvent from the gateway's publication bridge and retain minimized evidence. Deliver audit metadata through the documented event channel or an owner adapter. Replay the same stable identifier without creating duplicate audit evidence. |

## Dependencies, security and readiness

Gateway context, identity issuer, policy store and owner-controlled approval/audit sinks. ApiAccess.authenticate(credential) → Identity and authorize(Identity, action, resource_id?) → bool also secure REST. DashboardAccess(credential) → scoped expiring grant or None secures subscriptions. Test 401/403, cross-tenant denial, expired grants, 202 with no provider dispatch and audit outage. Phase 1 provides event delivery and audit references; integrity verification is owner work.

## Bound specifications

The [exchange catalog](../../backend/contracts/v1/examples.json) pairs each ID above with named input/output schemas and synthetic requests and responses. The assigned [protocol profiles](../../backend/contracts/v1/README.md) define transport, errors, deadlines and security behavior. The [dependency and readiness matrices](matrices_v1.md) identify missing implementations. For a missing domain adapter expect 501 only after successful access checks; an unavailable mandatory gateway adapter fails closed. Examples and stand-ins must be labeled synthetic. Breaking changes follow the v1 approval and parallel-version process in the contract index.
