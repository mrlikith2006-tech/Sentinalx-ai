# OPA (Open Policy Agent) evaluation — decision record

**Decision: not adopted for the initial policy engine.** The built-in
deterministic engine in `security/zero_trust/` is the production path for
Phase 2. OPA remains an optional future adapter behind the same decision
interface if rule complexity outgrows the YAML model.

## Evaluation criteria

| Criterion | Built-in engine | OPA sidecar |
|---|---|---|
| Decision latency in trusted path | In-process, microseconds | Network hop + serialization (≥1–5 ms typical, unbounded tail) |
| Failure modes | Exception → UNAVAILABLE → fail closed | Service down/slow → must fail closed anyway; adds a hard runtime dependency |
| Deployment cost | Zero new services | Extra container, bundle distribution, signing, HA concerns (Cline scope) |
| Rule expressiveness needed now | RBAC + ABAC conditions, priorities, deny precedence, approval escalation — fully covered | Rego is more expressive (graph recursion, partial eval) but current requirements don't need it |
| Audit/explainability | `PolicyDecision` carries rule ids, effects, priorities, reason codes natively | Requires mapping Rego traces back to our explanation model |
| Supply-chain / attack surface | PyYAML + pydantic only | Additional service to secure, patch, authenticate (workload identity for OPA itself) |
| Versioning/approval | Built-in propose→approve→activate with change history | OPA bundles have their own signing/distribution lifecycle to integrate |

## Why deferred, not rejected

- The policy model already supports the required semantics: explicit deny
  precedence, priority ordering, RBAC bindings, ABAC attribute conditions
  (eq/neq/in/nin/range/prefix/glob), org isolation, risk-informed (never
  risk-granting) decisions, and human-approved versioning.
- Introducing a network service into the authorization path adds a new
  single point of failure and a new trust boundary for marginal benefit at
  current rule complexity.
- If future requirements need cross-resource graph queries, large policy
  corpora, or third-party policy reuse, an `OpaPolicyEngine` adapter can be
  added behind `PolicyEvaluator`-compatible interface without changing
  callers or the frozen contracts.

## Revisit triggers

- Rule count or condition complexity grows beyond maintainable YAML.
- Requirement for policy simulation/what-if at scale.
- Need to share policy with non-Python components.
- Measured need for partial evaluation or graph-based authorization.

Recorded as ADR-008 in `docs/architecture/decisions.md`.
