"""Focused coverage for VectorAccessManager validation/filters/verify paths."""
import asyncio
from uuid import UUID, uuid4

import pytest

from backend.contracts.gateway import Check, Identity
from knowledge_security.vector_store.access_manager import VectorAccessManager

ORG = UUID(int=1)


def _payload(**over):
    p = {"org_id": str(ORG), "doc_ref": str(uuid4()), "doc_version": 1,
         "embedding_version": "e1", "text_sha256": "a" * 64,
         "classification": "INTERNAL", "purposes": ["audit"],
         "indexed_at": "2025-01-01T00:00:00+00:00"}
    p.update(over)
    return p


def test_validate_payload_all_rejection_branches():
    mgr = VectorAccessManager(authorize=None)
    assert mgr.validate_payload("not-a-dict", ORG)[1] == "payload_not_object"
    ok, _ = mgr.validate_payload(_payload(), ORG)
    assert ok
    # each required key missing
    for key in ("org_id", "doc_ref", "doc_version", "embedding_version",
                "text_sha256", "classification", "purposes", "indexed_at"):
        p = _payload()
        del p[key]
        ok, reason = mgr.validate_payload(p, ORG)
        assert not ok and reason == "missing_payload_keys", key
    # bad digest
    assert mgr.validate_payload(_payload(text_sha256="xyz"), ORG)[1] == "invalid_text_digest"
    assert mgr.validate_payload(_payload(text_sha256="A" * 64), ORG)[1] == "invalid_text_digest"
    # bad purposes
    assert mgr.validate_payload(_payload(purposes=[]), ORG)[1] == "invalid_purposes"
    assert mgr.validate_payload(_payload(purposes=["x" * 65]), ORG)[1] == "invalid_purposes"
    assert mgr.validate_payload(_payload(purposes="audit"), ORG)[1] == "invalid_purposes"
    # forbidden keys (case-insensitive)
    assert mgr.validate_payload(_payload(Email="a@b.c"), ORG)[1] == "forbidden_payload_keys"


def test_filter_constructors():
    base = VectorAccessManager.base_filter(ORG)
    assert base["must"][0]["key"] == "org_id"
    with_extra = VectorAccessManager.base_filter(ORG, [{"key": "x", "match": {"value": "y"}}])
    assert len(with_extra["must"]) == 2
    assert VectorAccessManager.purpose_filter("audit") == {"key": "purposes", "match": {"any": ["audit"]}}
    for ceiling, expected_min in (("PUBLIC", {"PUBLIC"}), ("INTERNAL", {"PUBLIC", "INTERNAL"}),
                                  ("CONFIDENTIAL", {"PUBLIC", "INTERNAL", "CONFIDENTIAL"}),
                                  ("RESTRICTED", {"PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED", "UNKNOWN"}),
                                  ("UNKNOWN", {"PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED", "UNKNOWN"}),
                                  ("BOGUS", {"PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED", "UNKNOWN"})):
        f = VectorAccessManager.classification_ceiling(ceiling)
        assert set(f["match"]["any"]) == expected_min, ceiling


def _point(payload):
    return {"payload": payload, "score": 0.9}


def test_verify_points_permitted_and_denied():
    doc_ok, doc_denied, doc_invalid = uuid4(), uuid4(), uuid4()

    async def authorize(identity, action, ref):
        return Check(permitted=ref != doc_denied)

    mgr = VectorAccessManager(authorize)
    identity = Identity(organization_id=ORG, agent_ref=uuid4())
    points = [
        _point(_payload(doc_ref=str(doc_ok))),
        _point(_payload(doc_ref=str(doc_denied))),
        _point(_payload(doc_ref=str(doc_invalid), org_id=str(UUID(int=9)))),  # org mismatch
        _point({"garbage": True}),                                            # invalid payload
    ]
    permitted, denied = asyncio.run(mgr.verify_points(identity, points))
    assert len(permitted) == 1
    assert denied == 3
    # same doc twice -> authorize called once per unique doc_ref
    calls = []

    async def counting_auth(identity, action, ref):
        calls.append(ref)
        return Check(permitted=True)

    mgr2 = VectorAccessManager(counting_auth)
    dup = [_point(_payload(doc_ref=str(doc_ok))), _point(_payload(doc_ref=str(doc_ok)))]
    permitted2, denied2 = asyncio.run(mgr2.verify_points(identity, dup))
    assert len(permitted2) == 2 and denied2 == 0
    assert len(calls) == 1


def test_verify_points_authorize_exception_denies():
    async def boom(identity, action, ref):
        raise RuntimeError("policy engine down")

    mgr = VectorAccessManager(boom)
    identity = Identity(organization_id=ORG, agent_ref=uuid4())
    permitted, denied = asyncio.run(mgr.verify_points(identity, [_point(_payload())]))
    assert permitted == [] and denied == 1
