# Threat model and security requirements

## Assets

Identity/session credentials; tenant separation; policy and approval state; prompt/tool inputs; retrieved documents; model outputs; audit integrity; provider credentials; model versions; event streams; and service availability.

## Adversaries and trust assumptions

Assume malicious or compromised clients, agents, tools, retrieved documents, model outputs, dependency responses, and event producers. A frontend is not trusted. Internal network location does not imply trust. Service workload identity, scoped authorization, validation, and auditable policy decisions are required. Database administrators and operators are privileged actors and require separated roles and audited access. The threat model does not assume hostile host kernels or cloud control planes are mitigated by application code.

## Main threats and controls

| Threat | Required control / owner |
|---|---|
| Prompt injection or indirect instruction in retrieved content | Treat content as data, validate source and citations, constrain tools, and have the gateway independently authorize every action. RAG/ML owners provide signals; gateway enforces. |
| Cross-tenant data exposure | Derive tenant from verified identity, tenant-scoped repository methods, authorization filters at retrieval, negative tests, and least-privilege service identities. |
| Forged identity, replayed session or privilege escalation | Verified issuer/audience/expiry, session revocation and continuous checks, scoped workload identity, short-lived credentials, replay/idempotency controls. Security owner. |
| Model or tool output triggers unauthorized action | No direct tool execution; parse allowlisted tool intents, reauthorize against current policy, require approval for elevated operations. Gateway/security owners. |
| Compromised downstream service or poisoned response | Authenticate service, validate schema/size/deadline, mark provenance, constrain influence to its defined signal; risk scorer cannot issue allows. |
| PII/secret leakage to model or logs | Data minimization, classification, redaction, provider allowlists, secret scanning, no raw payload logs, controlled retention. Gateway/RAG owners. |
| Audit tampering or event forgery | Append-only permissions, transactional outbox, signed/hash-linked records (design TBD), producer authorization, schema validation and integrity verification. |
| Denial of service / dependency exhaustion | Request and token quotas, bounded body and concurrency, timeouts, circuit breakers, queue limits, rate limits and graceful degradation. |
| Supply chain compromise | Pinned and reviewed dependencies, lockfiles, vulnerability scanning, minimal images, SBOM/provenance and controlled builds. |
| Unsafe research or simulation access to production | Synthetic/sanitized data, isolated network and credentials, resource limits, no production side effects, explicit authorization. |

## Gateway invariants

1. A provider is never invoked before an allow decision for the current principal, tenant, action and resource.
2. Missing, malformed, expired or conflicting identity/policy evidence cannot produce an allow.
3. Approval-required means no action is executed until an authorized, unexpired approval is revalidated.
4. A downstream risk score is evidence, not an authorization grant. Policy defines score thresholds and missing-signal behavior.
5. Model output, retrieved content, client-supplied tenant/role/trust claims and event payloads are untrusted.
6. Audit/event failure behavior is explicit; if durable decision recording is mandatory, do not return success without persistence.

Security verification scenarios should be authorized, isolated, deterministic, and use synthetic identities/data. No offensive testing against third-party systems is in scope.
