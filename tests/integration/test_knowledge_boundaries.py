"""Knowledge-security boundary tests.

INT-14 RAG <-> vector database: real ``LocalVectorStore`` (the dev/test
vector-store double implementing the Qdrant surface) wired into a real
``RetrievalValidator`` via a thin retrieve adapter. Authorization is enforced
at index and search; org isolation is structural.
INT-15 RAG <-> privacy: the validator's ``privacy`` port is backed by the
real ``PrivacyEngine`` (PiiDetector + DataRedactor), so retrieved documents
containing PII are denied before they reach the validated context.
INT-16 multimodal <-> privacy: ``TextValidator``'s privacy port is backed by
the same real ``PrivacyEngine`` — multimodal validation fails closed when the
privacy boundary denies.

MOCK-LABELED: embeddings are a deterministic hash-based double (no model);
identity is a fixed synthetic Identity; the retrieve port adapts store hits
to Document DTOs. No external vector DB, no network.
"""

from __future__ import annotations

import asyncio
import hashlib
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from backend.contracts.gateway import Authorization, Check, Identity
from knowledge_security.multimodal.text_validator import (
    TextItem,
    TextValidationRequest,
    TextValidator,
    ValidatorPorts,
)
from knowledge_security.privacy.data_redactor import DataRedactor, default_policy
from knowledge_security.privacy.pii_detector import PiiDetector
from knowledge_security.privacy.privacy_engine import (
    EngineConfig,
    PrivacyEngine,
    PrivacyItem,
    PrivacyPolicyView,
    PrivacyPorts,
    PrivacyRequest,
)
from knowledge_security.rag_security.contracts import Document, RagRequest
from knowledge_security.rag_security.retrieval_validator import (
    DefensiveFinding,
    RetrievalPorts,
    RetrievalValidator,
    SecurityCategory,
)
from knowledge_security.vector_store.qdrant_client import (
    EmbeddingResult,
    LocalVectorStore,
    StoreConfig,
)
from security.policies.config import load_privacy_policy

pytestmark = [pytest.mark.integration]

NOW = datetime(2026, 12, 6, tzinfo=UTC)
ORG = UUID("00000000-0000-4000-8000-0000000000a1")
AGENT = uuid4()
IDENTITY = Identity(organization_id=ORG, agent_ref=AGENT)
POLICY_VIEW = PrivacyPolicyView(load_privacy_policy())


def _embed(text: str) -> EmbeddingResult:
    """Deterministic 8-dim embedding double — MOCK, no model."""
    digest = hashlib.sha256(text.encode()).digest()
    vector = tuple(b / 255.0 for b in digest[:8])
    return EmbeddingResult(vector=vector, embedding_version="qa-embed-1",
                           model_id="qa-hash-embed", dim=8)


def _run(coro):
    return asyncio.run(coro)


async def _allow_all(identity, action, ref):
    return Check(permitted=True)


def _store(publish=None):
    return LocalVectorStore(
        StoreConfig(vector_size=8, url=None), embed=_embed,
        authorize=_allow_all, publish=publish)


class TestRagVectorBoundary:
    """INT-14."""

    def test_index_search_delete_roundtrip(self):
        store = _store()
        doc_ref = uuid4()

        async def scenario():
            await store.index(IDENTITY, doc_ref=doc_ref, doc_version=1,
                              text="synthetic runbook alpha", classification="INTERNAL",
                              purposes=("retrieval",))
            hits = await store.search(IDENTITY, text="runbook", limit=5)
            assert any(h.doc_ref == doc_ref for h in hits)
            remaining = await store.delete_document(IDENTITY, doc_ref)
            assert remaining == 0
            hits2 = await store.search(IDENTITY, text="runbook", limit=5)
            assert all(h.doc_ref != doc_ref for h in hits2)
        _run(scenario())

    def test_cross_org_documents_invisible(self):
        store = _store()
        other = Identity(organization_id=uuid4(), agent_ref=uuid4())
        doc_ref = uuid4()

        async def scenario():
            await store.index(IDENTITY, doc_ref=doc_ref, doc_version=1,
                              text="org-a secret handbook", classification="INTERNAL",
                              purposes=("retrieval",))
            hits = await store.search(other, text="handbook", limit=5)
            assert all(h.doc_ref != doc_ref for h in hits)
        _run(scenario())

    def test_index_denied_without_grant(self):
        async def deny(identity, action, ref):
            return Check(permitted=False)
        store = LocalVectorStore(StoreConfig(vector_size=8), embed=_embed,
                                 authorize=deny)

        async def scenario():
            with pytest.raises(PermissionError):
                await store.index(IDENTITY, doc_ref=uuid4(), doc_version=1,
                                  text="denied", classification="PUBLIC",
                                  purposes=("retrieval",))
        _run(scenario())

    def test_embedding_dim_mismatch_fails(self):
        bad = LocalVectorStore(StoreConfig(vector_size=16), embed=_embed,
                               authorize=_allow_all)

        async def scenario():
            with pytest.raises(ValueError, match="embedding_dim_mismatch"):
                await bad.index(IDENTITY, doc_ref=uuid4(), doc_version=1,
                                text="x", classification="PUBLIC",
                                purposes=("retrieval",))
        _run(scenario())

    def test_retrieval_validator_over_real_store(self):
        """Full seam: RagRequest -> validator -> retrieve port -> LocalVectorStore
        -> Document DTOs -> ValidatedContext. Adapter labeled MOCK."""
        store = _store()
        doc_ref, source_ref, collection = uuid4(), uuid4(), uuid4()
        text = "synthetic disaster recovery checklist"
        digest = hashlib.sha256(text.encode()).hexdigest()

        from datetime import timedelta

        from knowledge_security.rag_security.retrieval_validator import (
            ContextManifest,
        )

        manifests = {}

        async def retrieve(identity, request):
            hits = await store.search(identity, text=request.query, limit=5)
            docs = tuple(
                Document(organization_id=ORG, collection_ref=collection,
                         source_ref=source_ref, document_ref=h.doc_ref,
                         text=text, digest=digest)
                for h in hits if h.doc_ref == doc_ref)
            for d in docs:
                manifests[d.document_ref] = ContextManifest(
                    organization_id=d.organization_id,
                    collection_ref=d.collection_ref, source_ref=d.source_ref,
                    document_ref=d.document_ref, version=1,
                    provenance_ref=uuid4(), digest=d.digest,
                    updated_at=NOW - timedelta(hours=1),
                    expires_at=NOW + timedelta(days=1),
                    verified=True, source_active=True)
            return docs

        async def identify(credential):
            return IDENTITY

        async def authorize(identity, request, action, refs):
            return Authorization(outcome="allow", policy_version="qa-v1")

        async def manifest(identity, ref):
            return manifests.get(ref)

        async def privacy(identity, request, items):
            return Check(permitted=True)

        async def classify(identity, request, items):
            return DefensiveFinding(category=SecurityCategory.BENIGN,
                                    confidence=0.9, origin="mock")

        async def consistency(identity, items):
            return Check(permitted=True)

        async def similarity(query, items):
            from knowledge_security.rag_security.retrieval_validator import (
                lexical_similarity,
            )
            return await lexical_similarity(query, items)

        async def publish(event):
            pass

        ports = RetrievalPorts(identify=identify, authorize=authorize,
                               retrieve=retrieve, manifest=manifest,
                               privacy=privacy, classify=classify,
                               consistency=consistency, similarity=similarity,
                               publish=publish)
        from knowledge_security.rag_security.retrieval_validator import RetrievalPolicy
        validator = RetrievalValidator(ports, RetrievalPolicy(allow_mock_classifier=True), clock=lambda: NOW)

        async def scenario():
            await store.index(IDENTITY, doc_ref=doc_ref, doc_version=1,
                              text=text, classification="INTERNAL",
                              purposes=("retrieval",))
            request = RagRequest(request_id=uuid4(), agent_ref=AGENT,
                                 collection_ref=collection,
                                 source_refs=(source_ref,),
                                 query=text, limit=5)
            result = await validator.evaluate(request, "qa-cred")
            assert result.documents and result.documents[0].document_ref == doc_ref
        _run(scenario())


class _PrivacyBackedPorts:
    """Shared real-PrivacyEngine-backed privacy port factory."""

    @staticmethod
    def engine():
        detector = PiiDetector()
        ports = PrivacyPorts(
            identify=lambda c: _async_ret(IDENTITY),
            publish=lambda e: _async_ret(None))
        return PrivacyEngine(
            ports=ports, detector=detector,
            redactor=DataRedactor(detector, default_policy()),
            policy=POLICY_VIEW,
            config=EngineConfig(version="qa-boundary-v1"))

    @staticmethod
    def privacy_check(engine, declared_class=None):
        async def privacy(identity, request_or_texts, items=None):
            # Adapter: RetrievalPorts pass (identity, RagRequest, documents);
            # TextValidator/others pass (identity, texts). Normalize to texts.
            if items is not None:  # RAG shape
                texts = tuple(getattr(d, "text", str(d)) for d in items)
            elif isinstance(request_or_texts, tuple):
                texts = request_or_texts
            else:
                texts = (str(request_or_texts),)
            preq = PrivacyRequest(
                request_id=uuid4(), agent_ref=identity.agent_ref,
                purpose="retrieval", mode="assess",
                items=tuple(PrivacyItem(item_ref=uuid4(), text=t,
                                            declared_class=declared_class)
                            for t in texts))
            assessment = await engine.assess(preq, "qa-cred")
            # Deny only when the engine could not clear the content.
            return Check(permitted=assessment.outcome == "NO_SENSITIVE_DATA_DETECTED")
        return privacy


async def _async_ret(value):
    return value


class TestRagPrivacyBoundary:
    """INT-15."""

    def test_pii_document_denied_at_privacy_port(self):
        engine = _PrivacyBackedPorts.engine()
        privacy = _PrivacyBackedPorts.privacy_check(engine, declared_class="PUBLIC")

        async def scenario():
            # Benign text passes.
            ok = await privacy(IDENTITY, RagRequest(
                request_id=uuid4(), agent_ref=AGENT,
                collection_ref=uuid4(), source_refs=(uuid4(),),
                query="runbook", limit=5),
                (Document(organization_id=ORG, collection_ref=uuid4(),
                          source_ref=uuid4(), document_ref=uuid4(),
                          text="the quarterly planning checklist", digest="a" * 64),))
            assert ok.permitted
            # PII-laden text is denied by the real engine.
            bad = await privacy(IDENTITY, RagRequest(
                request_id=uuid4(), agent_ref=AGENT,
                collection_ref=uuid4(), source_refs=(uuid4(),),
                query="ssn", limit=5),
                (Document(organization_id=ORG, collection_ref=uuid4(),
                          source_ref=uuid4(), document_ref=uuid4(),
                          text="contact john.doe@example.com or call 555-123-4567",
                          digest="b" * 64),))
            assert not bad.permitted
        _run(scenario())

    def test_privacy_engine_unavailable_fails_closed(self):
        """If the privacy port raises, the validator must not complete."""
        async def boom(identity, request, items):
            raise ConnectionError("privacy engine down")

        async def identify(credential):
            return IDENTITY

        async def authorize(identity, request, action, refs):
            return Authorization(outcome="allow", policy_version="qa-v1")

        async def retrieve(identity, request):
            return ()

        async def manifest(identity, ref):
            return None

        async def classify(identity, request, items):
            return DefensiveFinding(category=SecurityCategory.BENIGN,
                                    confidence=0.9, origin="mock")

        async def consistency(identity, items):
            return Check(permitted=True)

        async def similarity(query, items):
            from knowledge_security.rag_security.retrieval_validator import (
                lexical_similarity,
            )
            return await lexical_similarity(query, items)

        async def publish(event):
            pass

        ports = RetrievalPorts(identify=identify, authorize=authorize,
                               retrieve=retrieve, manifest=manifest,
                               privacy=boom, classify=classify,
                               consistency=consistency, similarity=similarity,
                               publish=publish)
        from knowledge_security.rag_security.retrieval_validator import RetrievalPolicy
        validator = RetrievalValidator(ports, RetrievalPolicy(allow_mock_classifier=True), clock=lambda: NOW)

        async def scenario():
            request = RagRequest(request_id=uuid4(), agent_ref=AGENT,
                                 collection_ref=uuid4(),
                                 source_refs=(uuid4(),), query="x", limit=5)
            result = await validator.evaluate(request, "qa-cred")
            # Failure must surface as non-completed status, never silent pass.
            assert result.report.status != "completed"
        _run(scenario())


class TestMultimodalPrivacyBoundary:
    """INT-16."""

    def test_text_validator_denies_when_privacy_port_denies(self):
        engine = _PrivacyBackedPorts.engine()
        privacy = _PrivacyBackedPorts.privacy_check(engine, declared_class="PUBLIC")

        async def identify(credential):
            return IDENTITY

        async def authorize(identity, action, ref):
            return Check(permitted=True)

        async def publish(event):
            pass

        async def classify(text, language):
            return ("BENIGN", 0.9, "mock")

        ports = ValidatorPorts(identify=identify, authorize=authorize,
                               privacy=privacy, publish=publish,
                               classify=classify)
        validator = TextValidator(ports, detector=PiiDetector())

        async def scenario():
            pii_req = TextValidationRequest(
                request_id=uuid4(), agent_ref=AGENT, purpose="qa",
                items=(TextItem(item_ref=uuid4(),
                                text="email me at jane.doe@example.com please"),))
            # Privacy denial is fail-closed: the validator reports a denied/
            # unavailable outcome rather than completing the assessment.
            pii_report = await validator.assess(pii_req, "qa-cred")
            assert pii_report.status != "accepted"
            assert pii_report.status in {"unavailable", "rejected"}
            assert "denied" in pii_report.warnings or pii_report.item_count == 0

            benign_req = TextValidationRequest(
                request_id=uuid4(), agent_ref=AGENT, purpose="qa",
                items=(TextItem(item_ref=uuid4(),
                                text="the deployment runbook describes rollback steps"),))
            report = await validator.assess(benign_req, "qa-cred")
            assert report.items[0].status in {"accepted", "review_required"}
        _run(scenario())
