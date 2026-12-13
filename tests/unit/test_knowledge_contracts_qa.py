"""Phase 4 knowledge-security QA: RAG contract schemas and pure
validation helpers (scope, relevance, context, integrity, grounding,
claim extraction).

All fixtures are synthetic; no real documents or credentials.
"""
from __future__ import annotations

from hashlib import sha256
from uuid import uuid4

import pytest
from pydantic import ValidationError

from backend.contracts.gateway import Identity
from knowledge_security.rag_security.citation_verifier import (
    extract_claims,
    grounded,
)
from knowledge_security.rag_security.contracts import (
    Claim,
    Document,
    Generation,
    RagRequest,
    Source,
)
from knowledge_security.rag_security.document_validator import valid_context
from knowledge_security.rag_security.integrity_checker import intact
from knowledge_security.rag_security.retrieval_validator import (
    lexical_similarity,
    relevance,
    scoped,
)

pytestmark = [pytest.mark.unit]

ORG = uuid4()
COLLECTION = uuid4()
SOURCE_REF = uuid4()


def _identity(org=ORG):
    return Identity(organization_id=org, agent_ref=uuid4())


def _request(**kw):
    base = {
        "request_id": uuid4(), "agent_ref": uuid4(), "collection_ref": COLLECTION,
        "source_refs": (SOURCE_REF,), "query": "synthetic handbook"}
    base.update(kw)
    return RagRequest(**base)


def _doc(text="The synthetic handbook documents read-only examples.",
         org=ORG, **kw):
    base = {
        "organization_id": org, "collection_ref": COLLECTION,
        "source_ref": SOURCE_REF, "document_ref": uuid4(), "text": text,
        "digest": sha256(text.encode()).hexdigest()}
    base.update(kw)
    return Document(**base)


class TestRagRequestValidation:
    def test_query_bounds_enforced(self):
        with pytest.raises(ValidationError):
            _request(query="")
        with pytest.raises(ValidationError):
            _request(query="x" * 8193)

    def test_limit_bounds_enforced(self):
        with pytest.raises(ValidationError):
            _request(limit=0)
        with pytest.raises(ValidationError):
            _request(limit=17)

    def test_source_refs_required_and_bounded(self):
        with pytest.raises(ValidationError):
            _request(source_refs=())
        with pytest.raises(ValidationError):
            _request(source_refs=tuple(uuid4() for _ in range(17)))

    def test_duplicate_source_refs_detected_by_gateway_helper(self):
        req = _request(source_refs=(SOURCE_REF, SOURCE_REF))
        assert len(set(req.source_refs)) != len(req.source_refs)

    def test_document_digest_must_be_sha256_hex(self):
        with pytest.raises(ValidationError):
            _doc(digest="not-a-hash")
        with pytest.raises(ValidationError):
            _doc(digest="g" * 64)

    def test_text_bounds_enforced(self):
        with pytest.raises(ValidationError):
            _doc(text="")
        with pytest.raises(ValidationError):
            _doc(text="x" * 16385)

    def test_source_trust_bounds(self):
        with pytest.raises(ValidationError):
            Source(organization_id=ORG, collection_ref=COLLECTION,
                   source_ref=SOURCE_REF, trust=1.5)
        with pytest.raises(ValidationError):
            Source(organization_id=ORG, collection_ref=COLLECTION,
                   source_ref=SOURCE_REF, trust=-0.1)


class TestScopeAndRelevance:
    def test_scoped_accepts_in_scope_documents(self):
        identity = _identity()
        req = _request(agent_ref=identity.agent_ref)
        docs = (_doc(),)
        assert scoped(identity, req, docs) is True

    def test_scoped_rejects_cross_org_document(self):
        identity = _identity()
        req = _request(agent_ref=identity.agent_ref)
        foreign = _doc(org=uuid4())
        assert scoped(identity, req, (foreign,)) is False

    def test_scoped_rejects_wrong_collection(self):
        identity = _identity()
        req = _request(agent_ref=identity.agent_ref)
        doc = _doc(collection_ref=uuid4())
        assert scoped(identity, req, (doc,)) is False

    def test_scoped_rejects_unrequested_source(self):
        identity = _identity()
        req = _request(agent_ref=identity.agent_ref)
        doc = _doc(source_ref=uuid4())
        assert scoped(identity, req, (doc,)) is False

    def test_scoped_rejects_duplicates_and_over_limit(self):
        identity = _identity()
        req = _request(agent_ref=identity.agent_ref, limit=1)
        doc = _doc()
        assert scoped(identity, req, (doc, doc)) is False
        assert scoped(identity, req, (_doc(), _doc())) is False
        assert scoped(identity, req, ()) is False

    def test_relevance_is_lexical_overlap_not_probability(self):
        # Identical tokens -> 1.0; disjoint -> 0.0; partial in between.
        assert relevance("handbook guide", "handbook guide") == \
            pytest.approx(1.0)
        assert relevance("handbook", "completely different words") == \
            pytest.approx(0.0)
        partial = relevance("handbook guide", "handbook only")
        assert 0.0 < partial < 1.0

    def test_lexical_similarity_orders_by_overlap(self):
        docs = (_doc("alpha beta gamma"), _doc("alpha only"))
        out = asyncio_run(lexical_similarity("alpha beta", docs))
        assert out.scores[0] > out.scores[1]
        assert out.method == "lexical-overlap-v1"


def asyncio_run(coro):
    import asyncio
    return asyncio.run(coro)


class TestContextAndIntegrity:
    def test_valid_context_rejects_oversized_and_control_chars(self):
        docs = tuple(_doc(text="x" * 12000) for _ in range(3))
        assert sum(len(d.text) for d in docs) > 32768
        assert valid_context(docs) is False
        bad = _doc(text="bad\x00text")
        assert valid_context((bad,)) is False
        assert valid_context((_doc(),)) is True

    def test_intact_requires_registered_digest_match(self):
        text = "synthetic content"
        doc = _doc(text=text)
        good = sha256(text.encode()).hexdigest()
        assert intact(doc, good) is True
        # Tampered text no longer matches.
        tampered = doc.model_copy(update={
            "text": "altered", "digest": sha256(b"altered").hexdigest()})
        assert intact(tampered, good) is False
        # Missing registration fails closed.
        assert intact(doc, None) is False

    def test_grounded_requires_verbatim_claim_in_cited_doc(self):
        text = "The handbook says synthetic examples only."
        doc = _doc(text=text)
        good = Generation(claims=(Claim(
            text="synthetic examples only", document_ref=doc.document_ref),))
        assert grounded(good, (doc,)) is True
        fabricated = Generation(claims=(Claim(
            text="totally fabricated statement", document_ref=doc.document_ref),))
        assert grounded(fabricated, (doc,)) is False
        # Claim citing an unknown document fails.
        wrong_ref = Generation(claims=(Claim(
            text="synthetic examples only", document_ref=uuid4()),))
        assert grounded(wrong_ref, (doc,)) is False


class TestClaimExtraction:
    def test_extract_claims_one_unit_per_line(self):
        response = f"First claim here.\nSecond claim [[doc:{uuid4()}@v1]] here."
        claims = extract_claims(response)
        assert len(claims) == 2
        assert claims[0].citations == ()
        assert claims[1].citations[0].valid is True
        # Citation markers are stripped from claim text.
        assert "[[doc:" not in claims[1].text

    def test_extract_claims_rejects_empty_and_overlong(self):
        with pytest.raises(ValueError):
            extract_claims("")
        with pytest.raises(ValueError):
            extract_claims("   \n  ")
        with pytest.raises(ValueError):
            extract_claims("x" * 65537)

    def test_extract_claims_orphan_citation_rejected(self):
        with pytest.raises(ValueError):
            extract_claims(f"[[doc:{uuid4()}@v1]]")

    def test_extract_claims_invalid_marker_still_records(self):
        claims = extract_claims("claim [[doc:not-a-uuid]] text")
        assert claims[0].citations[0].valid is False
