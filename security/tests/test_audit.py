"""Audit framework: chained logging, integrity verification, history/export,
retention, tamper detection, minimization, append-only enforcement."""
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from security.audit.audit_logger import (
    AuditCategory,
    AuditDecision,
    AuditEvent,
    AuditLogger,
    InMemoryAuditStore,
)
from security.audit.event_history import (
    AuditHistoryQuery,
    EventHistory,
    RetentionPolicy,
)
from security.audit.integrity_verifier import (
    IntegrityStatus,
    IntegrityVerifier,
)
from security.tests.conftest import ORG, ORG_B


async def log_default(logger, org=ORG, **kw):
    args = {"organization_id": org, "category": AuditCategory.AUTHORIZATION,
            "action": "inference.generate", "actor_kind": "agent",
            "actor_ref": uuid4()}
    args.update(kw)
    return await logger.log(**args)


# -- logging & chain -------------------------------------------------------------

async def test_events_are_chained_and_sequenced():
    store = InMemoryAuditStore()
    logger = AuditLogger(store)
    e1 = await log_default(logger)
    e2 = await log_default(logger)
    assert e1.sequence == 0 and e2.sequence == 1
    assert e1.prev_hash == "GENESIS"
    assert e2.prev_hash == e1.entry_hash
    assert e1.entry_hash.startswith("sha256:")
    assert e1.event_id != e2.event_id
    assert e1.occurred_at.tzinfo is not None


async def test_org_chains_are_independent():
    logger = AuditLogger()
    a = await log_default(logger, ORG)
    b = await log_default(logger, ORG_B)
    assert a.sequence == 0 and b.sequence == 0
    assert a.prev_hash == b.prev_hash == "GENESIS"
    c = await log_default(logger, ORG)
    assert c.sequence == 1 and c.prev_hash == a.entry_hash


async def test_decision_and_correlation_fields():
    logger = AuditLogger()
    req, corr = uuid4(), uuid4()
    e = await log_default(
        logger, request_id=req, correlation_id=corr,
        decision=AuditDecision(outcome="deny",
                               policy_version="1.0.0",
                               reason_codes=("explicit_deny",)),
        approval_ref=uuid4(), resource_type="model", resource_id="local",
        subject_ref=uuid4(), detail="policy denied")
    assert e.decision.outcome == "deny"
    assert e.request_id == req and e.correlation_id == corr
    assert e.approval_ref is not None


async def test_schema_rejects_smuggled_fields():
    """extra='forbid' means credentials/payloads cannot enter the schema."""
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        AuditEvent(event_id=uuid4(), organization_id=ORG,
                   occurred_at=datetime.now(UTC),
                   category=AuditCategory.AUTHORIZATION,
                   action="x", actor_kind="agent", actor_ref=uuid4(),
                   sequence=0, password="hunter2")


async def test_append_only_store():
    store = InMemoryAuditStore()
    logger = AuditLogger(store)
    e = await log_default(logger)
    with pytest.raises(ValueError):
        await store.append(e)  # duplicate event_id rejected


# -- integrity verification ---------------------------------------------------------

async def test_valid_chain_verifies():
    store = InMemoryAuditStore()
    logger = AuditLogger(store)
    for _ in range(5):
        await log_default(logger)
    report = await IntegrityVerifier(store).verify_org(ORG)
    assert report.status is IntegrityStatus.VALID
    assert report.checked_events == 5 and report.ok


async def test_tampered_content_detected():
    store = InMemoryAuditStore()
    logger = AuditLogger(store)
    for _ in range(4):
        await log_default(logger)
    chain = await store.chain_for(ORG)
    victim = chain[1]
    tampered = victim.model_copy(update={"action": "admin.delete"})
    store._events[(ORG, victim.event_id)] = tampered
    report = await IntegrityVerifier(store).verify_org(ORG)
    assert report.status is IntegrityStatus.TAMPERED
    assert report.first_bad_sequence == 1
    assert report.reason == "hash_mismatch"


async def test_broken_link_detected():
    store = InMemoryAuditStore()
    logger = AuditLogger(store)
    for _ in range(3):
        await log_default(logger)
    chain = await store.chain_for(ORG)
    # Rewrite prev_hash on entry 2 without touching content hash.
    e2 = chain[2].model_copy(update={"prev_hash": "deadbeef"})
    store._events[(ORG, e2.event_id)] = e2
    report = await IntegrityVerifier(store).verify_org(ORG)
    assert report.status is IntegrityStatus.TAMPERED
    assert report.reason == "broken_link"


async def test_deleted_entry_detected_as_gap():
    store = InMemoryAuditStore()
    logger = AuditLogger(store)
    for _ in range(4):
        await log_default(logger)
    chain = await store.chain_for(ORG)
    victim = chain[1]
    del store._events[(ORG, victim.event_id)]
    store._chains[ORG].remove(victim.event_id)
    report = await IntegrityVerifier(store).verify_org(ORG)
    assert report.status is IntegrityStatus.GAP
    assert report.first_bad_sequence == 2  # next entry expects seq 1's hash


async def test_hmac_keyed_chain():
    key = b"synthetic-test-key"
    store = InMemoryAuditStore()
    logger = AuditLogger(store, hmac_key=key)
    await log_default(logger)
    assert (await store.chain_for(ORG))[0].entry_hash.startswith("hmac-sha256:")
    # Verifier without key fails -> keyed chain requires the key.
    bad = await IntegrityVerifier(store).verify_org(ORG)
    assert bad.status is IntegrityStatus.TAMPERED
    good = await IntegrityVerifier(store, hmac_key=key).verify_org(ORG)
    assert good.ok


async def test_integrity_failure_reporting():
    reports = []

    class Sink:
        async def report(self, report):
            reports.append(report)

    store = InMemoryAuditStore()
    logger = AuditLogger(store)
    await log_default(logger)
    e = (await store.chain_for(ORG))[0]
    store._events[(ORG, e.event_id)] = e.model_copy(
        update={"detail": "forged"})
    await IntegrityVerifier(store, sink=Sink()).verify_org(ORG)
    assert reports and reports[0].status is IntegrityStatus.TAMPERED


async def test_empty_org_chain():
    report = await IntegrityVerifier(InMemoryAuditStore()).verify_org(ORG)
    assert report.status is IntegrityStatus.EMPTY and report.ok


# -- history, export, retention -------------------------------------------------------

async def test_history_query_filters():
    logger = AuditLogger()
    actor = uuid4()
    await log_default(logger, actor_ref=actor, action="inference.generate")
    await log_default(logger, actor_ref=uuid4(), action="audit.read",
                      category=AuditCategory.AUTHENTICATION)
    hist = EventHistory(logger.store)
    rows = await hist.query(AuditHistoryQuery(
        organization_id=ORG, actor_ref=actor))
    assert len(rows) == 1 and rows[0].action == "inference.generate"
    rows = await hist.query(AuditHistoryQuery(
        organization_id=ORG, category=AuditCategory.AUTHENTICATION))
    assert len(rows) == 1
    rows = await hist.query(AuditHistoryQuery(
        organization_id=ORG, action_prefix="inference."))
    assert len(rows) == 1


async def test_export_jsonl_minimized():
    logger = AuditLogger()
    await log_default(logger, detail="deny")
    hist = EventHistory(logger.store)
    out = await hist.export_jsonl(AuditHistoryQuery(organization_id=ORG))
    line = json.loads(out.strip())
    assert line["category"] == "authz.decision"
    assert "entry_hash" in line and "prev_hash" in line
    # No free-form payload field exists in the schema.
    assert "payload" not in line and "arguments" not in line


async def test_retention_expiry_flagging():
    logger = AuditLogger()
    await log_default(logger)
    # Backdate an event beyond retention by rewriting occurred_at + chain is
    # broken, so instead test the filter with an old timestamp on a fresh
    # chain: create policy with 1-day retention and query 'expired' after
    # manually aging — simplest: policy with retention_days=1 and occurred_at
    # already old via direct store manipulation is chain-breaking; verify the
    # API contract on a fresh record (not expired).
    hist = EventHistory(logger.store,
                        retention=RetentionPolicy(retention_days=1))
    expired = await hist.expired(ORG)
    assert expired == []
    # Age the record legitimately by constructing an old event directly:
    aged = AuditEvent(
        event_id=uuid4(), organization_id=ORG,
        occurred_at=datetime.now(UTC) - timedelta(days=30),
        category=AuditCategory.AUTHORIZATION, action="x",
        actor_kind="agent", actor_ref=uuid4(), sequence=0)
    # Store it standalone (single-entry chain is still valid for expiry check).
    await logger.store.append(aged)
    expired = await hist.expired(ORG)
    assert any(e.event_id == aged.event_id for e in expired)


async def test_cross_tenant_history_isolation():
    logger = AuditLogger()
    await log_default(logger, ORG)
    await log_default(logger, ORG_B)
    hist = EventHistory(logger.store)
    assert len(await hist.query(AuditHistoryQuery(organization_id=ORG))) == 1
    assert len(await hist.query(AuditHistoryQuery(organization_id=ORG_B))) == 1
