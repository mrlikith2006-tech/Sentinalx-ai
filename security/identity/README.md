# security/identity — agent identity framework (Phase 2, step S1)

Implements the identity portion of `security/docs/phase_02_architecture.md`.
All cryptography is delegated to PyJWT + `cryptography` (RS256/ES256 via JWKS);
no custom crypto, no plaintext credential storage anywhere.

## Modules

| File | Responsibility |
|---|---|
| `agent_registry.py` | Agent lifecycle authority: registration, states, ownership, capability declarations, credential bindings/rotation, history, identity events. |
| `authentication.py` | OIDC JWT verification (`OidcIdentityVerifier`), JWKS providers, service/workload identity (`ServiceIdentityValidator`), Phase 1 `identify` adapter (`GatewayIdentityAdapter`), typed failure taxonomy. |
| `session_manager.py` | Short-lived opaque sessions: issuance, expiry, revocation (per-token, per-agent, per-credential), continuous-verification hook, session events. |
| `trust_score.py` | Deterministic trust signal (score/band/factors) — evidence for the policy engine, never authority. |

## Lifecycle states

`REGISTERED → ACTIVE ⇄ SUSPENDED → REVOKED | EXPIRED` (REVOKED/EXPIRED terminal).

- Only `ACTIVE` agents can authenticate (`AUTHENTICATABLE_STATES`).
- `suspend`/`reinstate` require a **human** actor with `agents.suspend`.
- `revoke`/`deregister` allowed for the agent owner or `agents.lifecycle`.
- `expire_due()` is a system sweep marking agents past `not_after` as EXPIRED.

## Required actor scopes

`agents.register`, `agents.lifecycle`, `agents.suspend`, `agents.credentials`,
`agents.read`. Registration additionally rejects agent-kind actors entirely —
agents cannot self-register.

## Documented assumptions

1. **Token contract (Keycloak-compatible).** Required claims: `iss`, `aud`,
   `exp`, `iat`, `sub`, `nbf`; `org_id` (or `tenant_id`) and `typ` in
   `{agent, service, user}`; `agent_ref` required for `typ=agent`.
   `scope`/`scp` carry scopes. Clock skew ≤ 30 s. Algorithms RS256/ES256 only.
2. **`credential_ref` = JWKS `kid`.** For OIDC agents the bound credential
   reference is the signing key ID. Key rotation = new `kid` bound via
   `rotate_credential`; the old `kid` stays verifiable for a bounded overlap
   (default 15 min) then fails with `CredentialExpired`. Per-token `jti`
   revocation is a future enhancement (needs a revocation store).
3. **Capabilities are declarations, not grants.** The registry stores the
   declared set as evidence; the policy engine decides. Privileged namespaces
   (`admin.`, `identity.`, `policy.`, `approval.`, `audit.`, `session.`,
   `agents.`) cannot be self-declared — `InvalidDeclaration`.
4. **Tokens never carry authority.** `agent_ref`/tenant claims inside a token
   are cross-checked against the registry; a token for org B referencing an
   org A agent is rejected. Token `scope` does not bypass registry state.
5. **Sessions are bearer-side opaque tokens.** Only the SHA-256 fingerprint
   is stored; TTL clamped to [30 s, 15 min] (default 5 min). Sessions do not
   replace credential verification — they are a revocation/continuous-check
   layer opened *after* `verify()`.
6. **Service identities are separate.** `typ=service` tokens require
   `aud = service_audience`, an active `ServiceBinding` in the catalog, and a
   `kid` listed in `credential_refs`. Agent and service types cannot be
   interchanged; audience is verified before the type check.
7. **Persistence is a port.** `IdentityStore`/`SessionStore`/`ServiceCatalog`
   ship with deterministic in-memory adapters for dev/test. Durable
   Postgres-backed adapters require Codex-owned tables (architecture doc CR-1);
   until then production wiring must treat persistence as unavailable and
   fail closed.
8. **Events are minimized.** `IdentityEvent` carries refs, kind, actor,
   timestamp and a ≤256-char detail — never tokens, keys or payloads.
   `IdentityEventSink` is a port; composition decides transport (CR-3 fan-out).
9. **Trust score is a signal.** Deterministic `trust-v1` formula documented in
   code; consumed by the policy engine as evidence only.
10. **Revocation propagation.** Credential revocation and agent
    suspension/revocation reject *new* authentications immediately; existing
    sessions are revoked via `SessionManager.revoke_agent_sessions` /
    `revoke_credential_sessions`, which composition should call on those
    transitions (wired in S6).

## Integration points (Phase 1 contracts, unmodified)

- `GatewayServices.identify`: `GatewayIdentityAdapter(verifier).identify`
  returns `backend.contracts.gateway.Identity`; `AuthenticationError` →
  `InvalidCredential` (401); non-agent principals rejected.
- REST `ApiAccess.authenticate`: `adapter.authenticate(credential)` returns
  the full `VerifiedPrincipal` for scope/resource checks (S6).
- `DomainService`/REST wiring is deferred to S6; nothing here modifies
  `backend/`.

## Testing

`pytest security/tests` — 48 tests, all synthetic (generated RSA keys,
`https://idp.synthetic.test` issuer). Covers every lifecycle transition,
org isolation, scope enforcement, human-only suspension, capability
validation, credential bind/rotate/revoke + overlap expiry, JWT
iss/aud/exp/nbf/signature/kid failures, agent-state gating, cross-tenant
reference rejection, service identity separation, gateway adapter 401
mapping, session expiry/revocation/continuous-check, TTL clamps, fingerprint
-only storage, trust bounds/determinism.

## Trust scoring assumptions & limitations (expanded, S6)

- **Evidence only.** `TrustAssessment` carries no permit/deny field. A high
  score cannot authorize access; the policy engine decides. Verified by test.
- **Experimental weights.** `TrustConfig` defaults (`trust-config-0.1.0-exp`)
  are uncalibrated heuristics requiring empirical validation against real
  incident data before production reliance. `config_version` is stamped on
  every assessment for interpretability.
- **Deterministic baseline only.** No behavioral ML, graph networks or
  adaptive learning — those belong to DeepSeek V4 Flash. `BehavioralSignals`
  is a typed placeholder and contributes nothing.
- **Missing signals never pass silently.** Unavailable inputs contribute 0,
  are recorded in `missing_signals`, and the factor is flagged `missing`.
- **Classifications**: VERIFIED / LIMITED / RESTRICTED / SUSPENDED / UNKNOWN.
  UNKNOWN when identity is unverified; SUSPENDED overrides numeric score for
  suspended/revoked agents.
- **Human adjustments** are bounded (±`max_adjustment`), reasoned, expiring,
  human-actor-only (`actor_kind="human"` enforced in signature).
- **Freshness**: assessments expire after `max_assessment_age_seconds`;
  `is_fresh()` lets callers reject stale evidence.
- **History & events**: every assessment and adjustment is persisted via the
  `TrustStore` port and published as `TrustEvent`s. In-memory adapter is
  dev/test; durable storage is Codex-owned (CR-1).
