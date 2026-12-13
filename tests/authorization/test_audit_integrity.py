"""Phase 2 audit QA: chained integrity, tamper/gap detection, append-only
semantics, retention flags and JSONL export.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from conftest import ORG, ORG_B
from pydantic import ValidationError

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

pytestmark = [pytest.mark.authorization, pytest.mark.unit]


async def _log(logger, org=ORG, **kw):
    defaults = {
        "organization_id": org,
        "category": AuditCategory.AUTHORIZATION,
        "action": "authz.check",
        "actor_kind": "agent",
        "actor_ref": uuid4(),
    }
    defaults.update(kw)
    return await logger.log(**defaults)


# ---------------------------------------------------------------------------
# Chaining
# ---------------------------------------------------------------------------


class TestChaining:
    async def test_gapless_sequence_and_hash_chain(self):
        logger = AuditLogger()
        e1 = await _log(logger)
        e2 = await _log(logger)
        e3 = await _log(logger)
        assert [e.sequence for e in (e1, e2, e3)] == [0, 1, 2]
        assert e1.prev_hash == "GENESIS"
        assert e2.prev_hash == e1.entry_hash
        assert e3.prev_hash == e2.entry_hash
        assert e1.entry_hash.startswith("sha256:")

    async def test_chains_are_per_org(self):
        logger = AuditLogger()
        a1 = await _log(logger, org=ORG)
        b1 = await _log(logger, org=ORG_B)
        a2 = await _log(logger, org=ORG)
        assert a1.sequence == 0 and b1.sequence == 0 and a2.sequence == 1
        assert a2.prev_hash == a1.entry_hash
        assert b1.prev_hash == "GENESIS"

    async def test_hmac_keyed_chain_differs(self):
        plain = AuditLogger()
        keyed = AuditLogger(hmac_key=b"qa-test-key")
        e_plain = await _log(plain)
        e_keyed = await _log(keyed)
        assert e_plain.entry_hash.startswith("sha256:")
        assert e_keyed.entry_hash.startswith("hmac-sha256:")
        assert e_plain.entry_hash != e_keyed.entry_hash

    async def test_decision_and_refs_recorded(self):
        logger = AuditLogger()
        approval_ref = uuid4()
        event = await _log(
            logger,
            decision=AuditDecision(
                outcome="approval_required",
                policy_version="1.0.0",
                reason_codes=("sensitive_tool",),
            ),
            approval_ref=approval_ref,
            subject_ref=uuid4(),
            resource_type="mcp_tool",
            resource_id="echo",
            request_id=uuid4(),
            correlation_id=uuid4(),
            detail="qa",
        )
        assert event.decision.outcome == "approval_required"
        assert event.approval_ref == approval_ref

    async def test_schema_forbids_extra_fields(self):
        """AuditEvent extra='forbid' makes payload smuggling impossible."""
        with pytest.raises(ValidationError):
            AuditEvent(
                event_id=uuid4(),
                organization_id=ORG,
                occurred_at=datetime.now(UTC),
                category=AuditCategory.AUTHORIZATION,
                action="x",
                actor_kind="agent",
                actor_ref=uuid4(),
                sequence=0,
                prev_hash="GENESIS",
                entry_hash="h",
                credential="super-secret",
            )  # type: ignore[call-arg]

    async def test_store_is_append_only(self):
        store = InMemoryAuditStore()
        logger = AuditLogger(store=store)
        event = await _log(logger)
        with pytest.raises(ValueError):
            await store.append(event)  # same (org, event_id) key


# ---------------------------------------------------------------------------
# Integrity verification
# ---------------------------------------------------------------------------


class TestIntegrityVerification:
    async def test_valid_chain_verifies(self):
        logger = AuditLogger()
        for _ in range(3):
            await _log(logger)
        report = await IntegrityVerifier(logger.store).verify_org(ORG)
        assert report.status is IntegrityStatus.VALID
        assert report.checked_events == 3
        assert report.ok

    async def test_empty_chain_is_valid(self):
        report = await IntegrityVerifier().verify_org(ORG)
        assert report.status is IntegrityStatus.EMPTY
        assert report.ok

    async def test_tampered_content_detected(self):
        store = InMemoryAuditStore()
        logger = AuditLogger(store=store)
        await _log(logger)
        await _log(logger)
        # Tamper: rewrite a stored event's detail without fixing hashes.
        chain = await store.chain_for(ORG)
        victim = chain[0]
        forged = victim.model_copy(update={"detail": "forged"})
        store._events[(ORG, victim.event_id)] = forged
        report = await IntegrityVerifier(store).verify_org(ORG)
        assert report.status is IntegrityStatus.TAMPERED
        assert report.first_bad_sequence == 0
        assert not report.ok

    async def test_broken_prev_hash_link_detected(self):
        store = InMemoryAuditStore()
        logger = AuditLogger(store=store)
        await _log(logger)
        await _log(logger)
        chain = await store.chain_for(ORG)
        # Corrupt the link field on the second entry (verifier sorts by
        # sequence, so reordering the index alone is a no-op).
        forged = chain[1].model_copy(update={"prev_hash": "sha256:deadbeef"})
        store._events[(ORG, forged.event_id)] = forged
        report = await IntegrityVerifier(store).verify_org(ORG)
        assert report.status in (IntegrityStatus.TAMPERED, IntegrityStatus.GAP)

    async def test_sequence_gap_detected(self):
        store = InMemoryAuditStore()
        logger = AuditLogger(store=store)
        await _log(logger)
        await _log(logger)
        await _log(logger)
        # Remove the middle event from the chain index only.
        middle = (await store.chain_for(ORG))[1]
        store._chains[ORG].remove(middle.event_id)
        report = await IntegrityVerifier(store).verify_org(ORG)
        assert report.status is IntegrityStatus.GAP
        # Detected at the first out-of-order sequence (event seq 2).
        assert report.first_bad_sequence == 2

    async def test_hmac_key_mismatch_detected(self):
        store = InMemoryAuditStore()
        logger = AuditLogger(store=store, hmac_key=b"key-a")
        await _log(logger)
        # Verifier with wrong key must not validate.
        report = await IntegrityVerifier(store, hmac_key=b"key-b").verify_org(ORG)
        assert report.status is IntegrityStatus.TAMPERED
        ok = await IntegrityVerifier(store, hmac_key=b"key-a").verify_org(ORG)
        assert ok.status is IntegrityStatus.VALID

    async def test_verify_all_covers_multiple_orgs(self):
        logger = AuditLogger()
        await _log(logger, org=ORG)
        await _log(logger, org=ORG_B)
        reports = await IntegrityVerifier(logger.store).verify_all([ORG, ORG_B])
        assert len(reports) == 2
        assert all(r.ok for r in reports)


# ---------------------------------------------------------------------------
# History / export / retention
# ---------------------------------------------------------------------------


class TestHistoryAndExport:
    async def _seed(self, logger, org=ORG):
        await _log(
            logger,
            org=org,
            action="authz.check",
            actor_ref=uuid4(),
            category=AuditCategory.AUTHORIZATION,
        )
        await _log(
            logger,
            org=org,
            action="agent.revoked",
            actor_kind="human",
            actor_ref=uuid4(),
            category=AuditCategory.IDENTITY_LIFECYCLE,
        )
        await _log(
            logger,
            org=org,
            action="approval.consumed",
            actor_kind="system",
            actor_ref=uuid4(),
            category=AuditCategory.APPROVAL,
        )

    async def test_query_filters(self):
        logger = AuditLogger()
        await self._seed(logger)
        history = EventHistory(logger.store)
        q = AuditHistoryQuery(organization_id=ORG, category=AuditCategory.AUTHORIZATION)
        rows = await history.query(q)
        assert len(rows) == 1
        assert rows[0].action == "authz.check"
        q2 = AuditHistoryQuery(organization_id=ORG, action_prefix="agent.")
        assert len(await history.query(q2)) == 1
        q3 = AuditHistoryQuery(organization_id=ORG, limit=2)
        assert len(await history.query(q3)) == 2

    async def test_export_jsonl_is_minimized(self):
        logger = AuditLogger()
        await self._seed(logger)
        history = EventHistory(logger.store)
        out = await history.export_jsonl(AuditHistoryQuery(organization_id=ORG))
        lines = [json.loads(line) for line in out.strip().splitlines()]
        assert len(lines) == 3
        for record in lines:
            # Minimized schema: integrity fields present, no payload keys.
            assert "entry_hash" in record and "sequence" in record
            assert "credential" not in record and "token" not in record

    async def test_retention_flags_expired_without_deleting(self):
        store = InMemoryAuditStore()
        logger = AuditLogger(store=store)
        old = await _log(logger)
        # Backdate the event beyond retention.
        aged = old.model_copy(update={"occurred_at": datetime.now(UTC) - timedelta(days=400)})
        store._events[(ORG, old.event_id)] = aged
        history = EventHistory(store, RetentionPolicy(retention_days=365))
        expired = await history.expired(ORG)
        assert [e.event_id for e in expired] == [old.event_id]
        # Still retrievable — flagging, not deletion.
        assert await store.get(ORG, old.event_id) is not None

    async def test_retention_category_filter(self):
        store = InMemoryAuditStore()
        logger = AuditLogger(store=store)
        e = await _log(logger, category=AuditCategory.TRUST)
        aged = e.model_copy(update={"occurred_at": datetime.now(UTC) - timedelta(days=400)})
        store._events[(ORG, e.event_id)] = aged
        history = EventHistory(
            store, RetentionPolicy(retention_days=365, categories=(AuditCategory.AUTHORIZATION,))
        )
        assert await history.expired(ORG) == []
