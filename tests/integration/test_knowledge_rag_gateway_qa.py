"""Phase 4 knowledge-security QA: RagGateway end-to-end with fully
mocked service ports — stage ordering, failure matrix, event hygiene,
and the trust-vs-authorization boundary.

Mock-based integration: no real vector DB, model, or policy service.
"""
from __future__ import annotations

import asyncio
from hashlib import sha256
from uuid import uuid4

import pytest

from backend.contracts.gateway import Authorization, Check, Identity
from knowledge_security.rag_security.contracts import (
    Claim,
    Document,
    Generation,
    RagRequest,
    Services,
    Source,
)
from knowledge_security.rag_security.rag_gateway import RagGateway
from knowledge_security.rag_security.source_trust import SourceRegistry

pytestmark = [pytest.mark.integration]

TEXT = "The synthetic handbook documents read-only examples for agents."


def _fixture(deny_actions=(), privacy_ok=True, source_approved=True,
             generate_text=None, retrieve_docs="default", identify_agent=None,
             publish_fail=False, query="synthetic handbook"):
    identity = Identity(organization_id=uuid4(), agent_ref=uuid4())
    agent = identify_agent or identity.agent_ref
    request = RagRequest(request_id=uuid4(), agent_ref=agent,
                         collection_ref=uuid4(), source_refs=(uuid4(),),
                         query=query)
    doc = Document(organization_id=identity.organization_id,
                   collection_ref=request.collection_ref,
                   source_ref=request.source_refs[0], document_ref=uuid4(),
                   text=TEXT, digest=sha256(TEXT.encode()).hexdigest())
    registry = SourceRegistry()
    registry.register(Source(
        organization_id=identity.organization_id,
        collection_ref=request.collection_ref,
        source_ref=doc.source_ref, trust=1.0,
        approved=source_approved), (doc,))
    calls = []
    events = []

    async def identify(credential):
        calls.append("identify")
        if credential == "bad-agent":
            return Identity(organization_id=identity.organization_id,
                            agent_ref=uuid4())
        return identity

    async def authorize(identity, request, action, refs):
        calls.append(action)
        outcome = "deny" if action in deny_actions else "allow"
        return Authorization(outcome=outcome, policy_version="qa-v1")

    async def retrieve(identity, request):
        calls.append("retrieve")
        if retrieve_docs == "default":
            return (doc,)
        return retrieve_docs

    async def privacy(identity, request, documents, generation=None):
        calls.append("privacy")
        if not privacy_ok:
            raise RuntimeError("privacy unavailable")
        return Check(permitted=True)

    async def generate(identity, request, documents):
        calls.append("generate")
        claim_text = generate_text if generate_text is not None else TEXT
        return Generation(claims=(Claim(text=claim_text,
                                        document_ref=doc.document_ref),))

    async def publish(event):
        calls.append("publish")
        if publish_fail:
            raise RuntimeError("sink down")
        events.append(event)

    services = Services(identify=identify, authorize=authorize,
                        retrieve=retrieve, privacy=privacy,
                        generate=generate, publish=publish)
    return identity, request, doc, registry, services, calls, events


class TestHappyPath:
    def test_completed_stage_ordering(self):
        _identity, request, doc, registry, services, calls, events = \
            _fixture()
        result = asyncio.run(RagGateway(services, registry).evaluate(
            request, "cred"))
        assert result.status == "completed"
        assert result.output == TEXT
        assert result.citations == (doc.document_ref,)
        assert result.confidence > 0
        assert calls == ["identify", "rag.retrieve", "privacy", "retrieve",
                         "rag.read", "privacy", "rag.generate", "generate",
                         "privacy", "rag.release", "publish"]
        assert events[0].stages == (
            "identity_verified", "retrieval_authorized", "query_validated",
            "retrieval_validated", "integrity_verified", "source_verified",
            "privacy_verified", "context_validated", "generated",
            "output_validated")
        assert events[0].result == "completed"
        assert events[0].policy_version == "qa-v1"

    def test_unapproved_source_blocks_before_generate(self):
        _, request, _, registry, services, calls, _ = _fixture(
            source_approved=False)
        result = asyncio.run(RagGateway(services, registry).evaluate(
            request, "cred"))
        assert result.status == "source_untrusted"
        assert "generate" not in calls

    def test_high_trust_cannot_override_authz_denial(self):
        # Source registered with trust=1.0 approved=True, yet rag.retrieve
        # is denied -> still denied. Trust is not an authorization grant.
        _, request, _, registry, services, calls, _ = _fixture(
            deny_actions={"rag.retrieve"})
        result = asyncio.run(RagGateway(services, registry).evaluate(
            request, "cred"))
        assert result.status == "authorization_deny"
        assert "retrieve" not in calls


class TestFailureMatrix:
    @pytest.mark.parametrize("action", [
        "rag.retrieve", "rag.read", "rag.generate", "rag.release"])
    def test_each_authorization_stage_fails_closed(self, action):
        _, request, _, registry, services, calls, _ = _fixture(
            deny_actions={action})
        result = asyncio.run(RagGateway(services, registry).evaluate(
            request, "cred"))
        assert result.status == "authorization_deny"
        assert result.output is None and result.citations == ()
        if action == "rag.generate":
            assert "generate" not in calls

    def test_agent_mismatch_denied_before_retrieval(self):
        _, request, _, registry, services, calls, _ = _fixture()
        result = asyncio.run(RagGateway(services, registry, ).evaluate(
            request, "bad-agent"))
        assert result.status == "identity_mismatch"
        assert "retrieve" not in calls

    def test_cross_tenant_document_denied(self):
        _identity, request, doc, registry, services, calls, _events = \
            _fixture()
        foreign = doc.model_copy(update={"organization_id": uuid4()})
        async def retrieve(i, r):
            return (foreign,)
        services = Services(
            identify=services.identify, authorize=services.authorize,
            retrieve=retrieve, privacy=services.privacy,
            generate=services.generate, publish=services.publish)
        result = asyncio.run(RagGateway(services, registry).evaluate(
            request, "cred"))
        assert result.status == "scope_denied"
        assert "generate" not in calls

    def test_integrity_mismatch_denied(self):
        _, request, doc, registry, services, calls, _ = _fixture()
        tampered = doc.model_copy(update={"text": "Altered synthetic text"})

        async def retrieve(i, r):
            return (tampered,)
        services = Services(
            identify=services.identify, authorize=services.authorize,
            retrieve=retrieve, privacy=services.privacy,
            generate=services.generate, publish=services.publish)
        result = asyncio.run(RagGateway(services, registry).evaluate(
            request, "cred"))
        assert result.status == "integrity_failed"
        assert "generate" not in calls

    def test_ungrounded_generation_rejected(self):
        _, request, _, registry, services, _calls, _ = _fixture(
            generate_text="A fabricated claim not present in sources.")
        result = asyncio.run(RagGateway(services, registry).evaluate(
            request, "cred"))
        assert result.status == "grounding_failed"
        assert result.output is None

    def test_no_relevant_context_rejected(self):
        # Query shares no tokens with the document -> relevance all zero.
        _, request, _, registry, services, _calls, _ = _fixture(
            query="zzz qqq unrelated")
        result = asyncio.run(RagGateway(services, registry).evaluate(
            request, "cred"))
        assert result.status == "insufficient_context"

    def test_privacy_failure_blocks(self):
        _, request, _, registry, services, calls, _ = _fixture(
            privacy_ok=False)
        result = asyncio.run(RagGateway(services, registry).evaluate(
            request, "cred"))
        assert result.status == "unavailable"
        assert "generate" not in calls

    def test_publish_failure_marks_event_unavailable(self):
        _, request, _, registry, services, _calls, _ = _fixture(
            publish_fail=True)
        result = asyncio.run(RagGateway(services, registry).evaluate(
            request, "cred"))
        assert result.status == "event_unavailable"
        assert result.output is None

    def test_gateway_timeout(self):
        _, request, _, registry, services, _calls, _ = _fixture()

        async def slow_identify(credential):
            await asyncio.sleep(5)
            return services.identify and await services.identify(credential)
        services = Services(
            identify=slow_identify, authorize=services.authorize,
            retrieve=services.retrieve, privacy=services.privacy,
            generate=services.generate, publish=services.publish)
        result = asyncio.run(RagGateway(services, registry,
                                        timeout=0.05).evaluate(
            request, "cred"))
        assert result.status == "timeout"
        assert result.output is None

    def test_invalid_timeout_rejected_at_construction(self):
        _, _request, _, registry, services, _, _ = _fixture()
        for bad in (0, -1, 31):
            with pytest.raises(ValueError):
                RagGateway(services, registry, timeout=bad)


class TestEventHygiene:
    def test_events_never_contain_document_text(self):
        _, request, doc, registry, services, _calls, events = _fixture()
        asyncio.run(RagGateway(services, registry).evaluate(request, "cred"))
        for event in events:
            dumped = event.model_dump_json()
            assert TEXT not in dumped
            assert doc.text not in dumped

    def test_failure_events_record_stages_and_status(self):
        _, request, _, registry, services, _calls, events = _fixture(
            deny_actions={"rag.read"})
        asyncio.run(RagGateway(services, registry).evaluate(request, "cred"))
        assert len(events) == 1
        assert events[0].result == "authorization_deny"
        assert "retrieval_validated" not in events[0].stages

    def test_duplicate_source_refs_rejected(self):
        _, request, _, registry, services, _calls, _events = _fixture()
        bad = request.model_copy(update={
            "source_refs": (request.source_refs[0], request.source_refs[0])})
        result = asyncio.run(RagGateway(services, registry).evaluate(
            bad, "cred"))
        assert result.status == "invalid_query"

    def test_empty_retrieval_rejected(self):
        _, request, _, registry, services, _calls, _ = _fixture(
            retrieve_docs=())
        result = asyncio.run(RagGateway(services, registry).evaluate(
            request, "cred"))
        # Empty retrieval fails scope validation (scoped() requires docs).
        assert result.status == "scope_denied"

    def test_result_is_metadata_only_on_failure(self):
        _, request, _, registry, services, _, _ = _fixture(
            source_approved=False)
        result = asyncio.run(RagGateway(services, registry).evaluate(
            request, "cred"))
        dumped = result.model_dump_json()
        assert TEXT not in dumped
