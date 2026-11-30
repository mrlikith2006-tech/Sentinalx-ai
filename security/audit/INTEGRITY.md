# Audit integrity model (Phase 2, step S7)

## What this is — and is not

`security/audit/` is the **integrity layer** for security audit records. It
complements — never replaces — Codex's central `EventManager`
(`backend/core/event_manager.py`), which remains the authoritative tenant-
scoped event bus. Domain modules publish their own events; this logger
records the security-relevant subset as chained, verifiable entries.

## Integrity model

Each `AuditEvent` is appended to a **per-organization hash chain**:

```
entry_hash = SHA256( prev_hash || canonical_json(event_without_chain_fields) )
```

- `sequence` is gapless per org (0,1,2,...); `prev_hash` of entry *n* equals
  `entry_hash` of entry *n-1*; genesis prev is `"GENESIS"`.
- Optional `hmac_key` upgrades the MAC to HMAC-SHA256 — use whenever the
  store is writable by parties other than the logger.
- `IntegrityVerifier.verify_org` recomputes the whole chain and reports the
  first bad sequence with a stable reason (`sequence_gap`, `broken_link`,
  `hash_mismatch`). Reports go to `AuditIntegritySink` (alerting hook).

## Tamper-evident vs tamper-proof

- **Tamper-evident**: modifying, deleting or reordering a stored entry
  breaks the chain and is detected on next verification.
- **NOT tamper-proof**: an attacker with write access can rewrite the entire
  chain and recompute hashes. The unkeyed SHA-256 chain only detects
  *partial* tampering. Defenses, in order of strength:
  1. `hmac_key` — offline recomputation requires the key;
  2. durable/WORM or append-only Postgres storage (Codex-owned, CR-1);
  3. periodic external anchoring (e.g. signed checkpoint export) — future.
- The in-memory store is dev/test only and provides neither durability nor
  real append-only guarantees.

## Trust assumptions

- The logger is the only writer; `sequence`/`prev_hash` are assigned under a
  per-org lock at append time.
- Actor references (`actor_ref`, `subject_ref`) are verified identity IDs —
  callers must pass values from `VerifiedPrincipal`/registry, never
  request-asserted claims.
- `request_id`/`correlation_id` come from the gateway's verified context.

## Minimization

`AuditEvent` uses `extra="forbid"` and typed fields only: refs, action names,
decision outcomes, policy versions, approval refs, bounded detail strings.
**Credentials, tokens, prompts, arguments and payloads cannot be represented
in the schema** — there is no free-form payload field.

## Verification procedure

```python
verifier = IntegrityVerifier(store=..., hmac_key=...)
report = await verifier.verify_org(org_id)
report.ok            # VALID or EMPTY
report.status        # valid | tampered | gap | empty
report.first_bad_sequence, report.reason
```

Run continuously (scheduled job) and on-demand after any storage incident.
Failures must alert via `AuditIntegritySink` and be themselves audited
(category `audit.integrity`).

## Retention & export

`EventHistory` provides org-scoped queries (category/actor/subject/action/
time range), JSONL export for SIEM, and `expired()` flagging past
`RetentionPolicy.retention_days`. Deletion enforcement belongs to the
storage owner — this layer never deletes audit records.

## Event coverage

`AuditCategory` covers: identity lifecycle, authentication, authorization,
permission changes, policy updates, MCP tool requests, approval decisions,
trust assessments, and integrity failures — matching every required event
class. Producers wire their existing sinks to `AuditLogger.log`.
