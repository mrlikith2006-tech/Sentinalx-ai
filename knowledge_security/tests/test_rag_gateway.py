"""Synthetic, in-memory service fixtures; no real policy or model services."""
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


@pytest.mark.parametrize("failure", [None, "authorization", "privacy", "tenant", "integrity", "citation", "publish", "timeout", "agent", "source", "release"])
def test_security_boundaries(failure):
    identity = Identity(organization_id=uuid4(), agent_ref=uuid4())
    request = RagRequest(request_id=uuid4(), agent_ref=identity.agent_ref, collection_ref=uuid4(), source_refs=(uuid4(),), query="synthetic handbook")
    text = "The synthetic handbook documents read-only examples."
    doc = Document(organization_id=identity.organization_id, collection_ref=request.collection_ref, source_ref=request.source_refs[0], document_ref=uuid4(), text=text, digest=sha256(text.encode()).hexdigest())
    registry = SourceRegistry()
    registry.register(Source(organization_id=identity.organization_id, collection_ref=request.collection_ref, source_ref=doc.source_ref, trust=1.0, approved=failure != "source"), (doc,))
    calls = []
    events = []

    async def identify(credential):
        return identity if failure != "agent" else Identity(organization_id=identity.organization_id, agent_ref=uuid4())

    async def authorize(identity, request, action, refs):
        calls.append(action)
        return Authorization(outcome="deny" if failure == "authorization" or (failure == "release" and action == "rag.release") else "allow", policy_version="synthetic-v1")

    async def retrieve(identity, request):
        calls.append("retrieve")
        if failure == "timeout":
            await asyncio.sleep(1)
        if failure == "tenant":
            return (doc.model_copy(update={"organization_id": uuid4()}),)
        if failure == "integrity":
            return (doc.model_copy(update={"text": "Altered synthetic handbook"}),)
        return (doc,)

    async def privacy(*args):
        if failure == "privacy":
            raise RuntimeError("synthetic unavailable")
        return Check(permitted=True)

    async def generate(identity, request, documents):
        calls.append("generate")
        return Generation(claims=(Claim(text="fabricated" if failure == "citation" else text, document_ref=doc.document_ref),))

    async def publish(event):
        if failure == "publish":
            raise RuntimeError("synthetic unavailable")
        events.append(event)

    services = Services(identify, authorize, retrieve, privacy, generate, publish)
    result = asyncio.run(RagGateway(services, registry, timeout=0.05).evaluate(request, "synthetic"))
    if failure is None:
        assert result.status == "completed" and result.output == text
        assert result.citations == (doc.document_ref,)
    else:
        assert result.status != "completed" and result.output is None and not result.citations
    if failure in {"authorization", "privacy", "agent"}:
        assert "retrieve" not in calls
    if failure in {"tenant", "integrity", "source", "timeout"}:
        assert "generate" not in calls
    assert failure == "publish" or len(events) == 1
    assert all(text not in event.model_dump_json() for event in events)
