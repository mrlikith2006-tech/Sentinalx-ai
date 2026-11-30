# Dynamic permission semantics (Phase 2, step S3)

## Permission classes

| Permission | Scope |
|---|---|
| `resources.read` | Read approved resources |
| `resources.write` | Write approved resources |
| `tools.invoke` | Invoke approved tools |
| `security.events.read` | View security events |
| `agents.manage` | Manage assigned agents (**privileged**) |
| `approvals.request` | Request human approval |
| `research.read` | View authorized research results |
| `policies.manage` | Manage approved policies (**privileged**) |
| `permissions.manage` | Manage permission grants (**privileged**) |

## Grant model

A `PermissionGrant` binds `(org, subject_ref, permission)` with optional
scoping:

- `resource_type` / `resource_id` (fnmatch glob) — resource-specific grants.
- `action` (prefix match) — action-specific grants.
- `expires_at` — temporary permissions; lazily enforced by `is_live` and
  swept by `expire_due()`.
- `session_bound` + `bound_session_id` — valid only for the approved session.
- `status`: `pending_approval → active → revoked | expired`.

Least privilege: nothing is implied. A grant covers exactly what it names;
`check()` returns `no_grants`/`no_live_grant` otherwise.

## Effective permissions

`effective = (own live grants ∪ inherited live grants) − matching restrictions`

- **Inheritance**: `InheritanceLink(child → parent)`; child inherits parent's
  grants, resolved BFS up to depth 8 with cycle protection. Links are
  management operations, never self-service.
- **Restrictions**: `PermissionRestriction` subtracts matching accesses for a
  subject (and its descendants through inheritance). A restriction field left
  unset applies broadly within its permission.
- Restrictions are evaluated **before** grants — explicit deny wins.

## Management rules

- `permissions.manage`/`permissions.request`/`permissions.approve` scopes gate
  operations; **agent principals can never manage permissions** — agents
  cannot modify their own or others' grants.
- **Privileged permissions** (`permissions.manage`, `policies.manage`,
  `agents.manage`) require `pending_approval` → approval by a **different
  human** (`permissions.approve`, human-only). Self-approval is rejected.
- Standard permissions activate immediately for an authorized manager.
- Cross-tenant operations are impossible: grants are stored under the actor's
  org and checks are org-scoped.

## Decision caching — safe invalidation

`AccessController.check` caches decisions keyed by
`(org, subject, permission, resource, action, session, grants_version)`.

- Every grant/restriction/inheritance mutation bumps the subject's version →
  **revoked permissions can never be served from a stale entry**.
- Cache entries also record the earliest covering grant `expires_at` and are
  not served past it (verified by test).
- TTL bound (default 5 s) as a second safety net; `ContinuousVerifier`
  defaults to `bypass_cache=True` for the security-sensitive path.
- `invalidate(org, subject)` forces a version bump for suspected compromise.

## Continuous verification

`ContinuousVerifier.verify()` per call:

1. Optional session check (`SessionVerifier` protocol; adapter provided for
   `SessionManager`) — invalid session ⇒ deny.
2. Optional lifecycle check (`SubjectStateVerifier`; adapter provided for
   `AgentRegistry`) — non-active subject ⇒ deny when `require_active_state`.
3. Grant evaluation (cache bypass by default).

Checker failures fail closed. Verifier/adapters are injected; composition
wiring is S6.

## Events & history

Every mutation emits a `PermissionEvent` (grant requested/approved/rejected/
revoked/expired, restriction added/lifted, inheritance added/removed) via
`PermissionEventSink` and is retained per-subject for `history()`. Events
carry refs, permission names and bounded detail — never payloads.

## Persistence

`PermissionStore` is a port; `InMemoryPermissionStore` is the deterministic
dev/test adapter. Durable storage requires Codex-owned tables (architecture
doc CR-1); production wiring must fail closed until then.

## Tests

`security/tests/test_permissions.py` — 25 tests covering all required
behaviors including stale-cache revocation, expiry, session binding,
inheritance/restriction interaction, agent self-management denial,
self-approval denial, cross-tenant isolation, and continuous verification.
