"""Phase 4 knowledge-security QA: RetrievalValidator.evaluate —
independent authorization, scope/org isolation, manifest consistency,
freshness, integrity, dedup, privacy, classification, similarity,
and timeout handling.

All ports are deterministic in-memory doubles; documents synthetic.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import uuid4

import pytest

from backend.contracts.gateway import (
    Authorization,
    Check,
    Identity,
)
from knowledge_security.rag_security.contracts import Document, RagRequest
from knowledge_security.rag_security.retrieval_validator import (
    ContextManifest,
    DefensiveFinding,
    EmbeddingSimilarity,
    RetrievalPolicy,
    RetrievalPorts,
    RetrievalValidator,
    ValidatedContext,
    lexical_similarity,
)
from ml_engine.training.schema import SecurityCategory

pytestmark = [pytest.mark.unit]

NOW = datetime(2026, 12, 6, tzinfo=UTC)


def _doc(text="synthetic handbook entry", org=None, **kw):
    text = kw.pop("text", text)
    base = {
        "organization_id": org or ORG,
        "collection_ref": COLLECTION,
        "source_ref": SOURCE_REF,
        "document_ref": uuid4(),
        "text": text,
        "digest": sha256(text.encode()).hexdigest(),
    }
    base.update(kw)
    return Document(**base)


def _manifest(doc, **kw):
    base = {
        "organization_id": doc.organization_id,
        "collection_ref": doc.collection_ref,
        "source_ref": doc.source_ref,
        "document_ref": doc.document_ref,
        "version": 1,
        "provenance_ref": uuid4(),
        "digest": doc.digest,
        "updated_at": NOW - timedelta(hours=1),
        "expires_at": NOW + timedelta(days=1),
        "verified": True,
        "source_active": True,
    }
    base.update(kw)
    return ContextManifest(**base)


ORG = uuid4()
COLLECTION = uuid4()
SOURCE_REF = uuid4()
AGENT = uuid4()


class Harness:
    def __init__(
        self,
        docs=None,
        deny_actions=(),
        privacy_ok=True,
        classify_finding=None,
        similarity=None,
        manifest_overrides=None,
        consistency_ok=True,
        identify_fail=False,
        retrieve_fail=False,
        publish_fail=False,
    ):
        self.identity = Identity(organization_id=ORG, agent_ref=AGENT)
        self.docs = list(docs if docs is not None else [_doc()])
        self.manifests = {d.document_ref: _manifest(d) for d in self.docs}
        for ref, over in (manifest_overrides or {}).items():
            self.manifests[ref] = _manifest(
                next(d for d in self.docs if d.document_ref == ref), **over
            )
        self.deny_actions = set(deny_actions)
        self.authz_calls = []
        self.privacy_ok = privacy_ok
        self.finding = classify_finding or DefensiveFinding(
            category=SecurityCategory.BENIGN, confidence=0.9, origin="model"
        )
        self.similarity = similarity
        self.consistency_ok = consistency_ok
        self.identify_fail = identify_fail
        self.retrieve_fail = retrieve_fail
        self.publish_fail = publish_fail
        self.published = []

        async def identify(credential):
            if self.identify_fail:
                raise ConnectionError("identity down")
            return self.identity

        async def authorize(identity, request, action, refs):
            self.authz_calls.append((action, tuple(refs)))
            if action in self.deny_actions:
                return Authorization(outcome="deny", policy_version="test-v1")
            return Authorization(outcome="allow", policy_version="test-v1")

        async def retrieve(identity, request):
            if self.retrieve_fail:
                raise ConnectionError("vector db down")
            return tuple(self.docs)

        async def manifest(identity, ref):
            return self.manifests.get(ref)

        async def privacy(identity, request, items):
            return Check(permitted=self.privacy_ok)

        async def classify(identity, request, items):
            return self.finding

        async def consistency(identity, items):
            return Check(permitted=self.consistency_ok)

        async def similarity(query, items):
            if self.similarity is not None:
                return await self.similarity(query, items)
            return await lexical_similarity(query, items)

        async def publish(event):
            if self.publish_fail:
                raise RuntimeError("sink down")
            self.published.append(event)

        self.ports = RetrievalPorts(
            identify=identify,
            authorize=authorize,
            retrieve=retrieve,
            manifest=manifest,
            privacy=privacy,
            classify=classify,
            consistency=consistency,
            similarity=similarity,
            publish=publish,
        )
        self.validator = RetrievalValidator(self.ports, clock=lambda: NOW)

    def request(self, **kw):
        base = {
            "request_id": uuid4(),
            "agent_ref": AGENT,
            "collection_ref": COLLECTION,
            "source_refs": (SOURCE_REF,),
            "query": "synthetic handbook",
        }
        base.update(kw)
        return RagRequest(**base)


def _run(coro):
    return asyncio.run(coro)


class TestHappyPath:
    def test_completed_returns_validated_context(self):
        doc = _doc("the synthetic handbook documents examples")
        h = Harness(docs=[doc])
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert isinstance(out, ValidatedContext)
        assert out.report.status == "completed"
        assert out.documents == (doc,)
        assert out.report.provenance[0].document_ref == doc.document_ref
        # Exactly one audit event published with blocked/assessed kind.
        assert len(h.published) == 1

    def test_relevance_orders_provenance(self):
        low = _doc("unrelated zebra content")
        high = _doc("synthetic handbook entry")
        h = Harness(docs=[low, high])
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "completed"
        refs = [p.document_ref for p in out.report.provenance]
        assert refs[0] == high.document_ref

    def test_authorization_actions_in_order(self):
        h = Harness()
        _run(h.validator.evaluate(h.request(), "cred"))
        actions = [a for a, _ in h.authz_calls]
        assert actions[0] == "rag.retrieve"
        assert "rag.read" in actions
        assert "rag.context.deliver" in actions


class TestAuthorizationEnforcement:
    def test_retrieve_denied_returns_no_documents(self):
        h = Harness(deny_actions={"rag.retrieve"})
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "authorization_deny"
        assert out.documents == ()

    def test_per_document_read_denial_blocks(self):
        doc = _doc()
        h = Harness(docs=[doc], deny_actions={"rag.read"})
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "authorization_deny"
        assert out.documents == ()

    def test_deliver_denial_blocks_release(self):
        h = Harness(deny_actions={"rag.context.deliver"})
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "authorization_deny"
        assert out.documents == ()

    def test_approval_required_is_not_allow(self):
        class P(Harness):
            pass

        h = Harness()

        async def authorize(identity, request, action, refs):
            h.authz_calls.append((action, tuple(refs)))
            return Authorization(outcome="approval_required", policy_version="test-v1")

        h.ports = RetrievalPorts(
            identify=h.ports.identify,
            authorize=authorize,
            retrieve=h.ports.retrieve,
            manifest=h.ports.manifest,
            privacy=h.ports.privacy,
            classify=h.ports.classify,
            consistency=h.ports.consistency,
            similarity=h.ports.similarity,
            publish=h.ports.publish,
        )
        h.validator = RetrievalValidator(h.ports, clock=lambda: NOW)
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "authorization_approval_required"
        assert out.documents == ()


class TestScopeAndIsolation:
    def test_cross_org_document_denied(self):
        foreign = _doc(org=uuid4())
        h = Harness(docs=[foreign])
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "scope_denied"
        assert out.documents == ()

    def test_wrong_collection_denied(self):
        doc = _doc(collection_ref=uuid4())
        h = Harness(docs=[doc])
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "scope_denied"

    def test_unrequested_source_denied(self):
        doc = _doc(source_ref=uuid4())
        h = Harness(docs=[doc])
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "scope_denied"

    def test_identity_mismatch_denied(self):
        h = Harness()
        req = h.request(agent_ref=uuid4())  # not the identified agent
        out = _run(h.validator.evaluate(req, "cred"))
        assert out.report.status == "identity_mismatch"
        assert out.documents == ()

    def test_duplicate_source_refs_rejected(self):
        h = Harness()
        req = h.request(source_refs=(SOURCE_REF, SOURCE_REF))
        out = _run(h.validator.evaluate(req, "cred"))
        assert out.report.status == "invalid_query"


class TestManifestAndIntegrity:
    def test_unknown_document_denied(self):
        doc = _doc()
        h = Harness(docs=[doc])
        del h.manifests[doc.document_ref]
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "unknown_document"

    def test_manifest_field_mismatch_denied(self):
        doc = _doc()
        Harness(docs=[doc], manifest_overrides={doc.document_ref: {"version": 2}})
        # version isn't in the compared fields; use digest mismatch instead
        h2 = Harness(docs=[doc], manifest_overrides={doc.document_ref: {"digest": "0" * 64}})
        out = _run(h2.validator.evaluate(h2.request(), "cred"))
        assert out.report.status == "manifest_mismatch"

    def test_unverified_document_denied(self):
        doc = _doc()
        h = Harness(docs=[doc], manifest_overrides={doc.document_ref: {"verified": False}})
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "document_unverified"

    def test_inactive_source_denied(self):
        doc = _doc()
        h = Harness(docs=[doc], manifest_overrides={doc.document_ref: {"source_active": False}})
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "document_unverified"

    def test_stale_context_denied(self):
        doc = _doc()
        h = Harness(
            docs=[doc],
            manifest_overrides={doc.document_ref: {"updated_at": NOW - timedelta(days=2)}},
        )
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "stale_context"

    def test_expired_context_denied(self):
        doc = _doc()
        h = Harness(
            docs=[doc],
            manifest_overrides={doc.document_ref: {"expires_at": NOW - timedelta(seconds=1)}},
        )
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "stale_context"

    def test_future_manifest_denied(self):
        doc = _doc()
        h = Harness(
            docs=[doc],
            manifest_overrides={doc.document_ref: {"updated_at": NOW + timedelta(hours=1)}},
        )
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "stale_context"

    def test_digest_mismatch_is_integrity_failure(self):
        doc = _doc()
        tampered = doc.model_copy(update={"text": "altered content"})
        # digest no longer matches text; manifest digest is original
        h = Harness(docs=[tampered])
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "integrity_failed"

    def test_duplicate_documents_collapse(self):
        doc = _doc("synthetic handbook duplicate")
        dupe = doc.model_copy(update={"document_ref": uuid4()})
        # different ref but same digest+text -> dedup by digest
        h = Harness(docs=[doc, dupe])
        # manifests for dupe missing -> unknown_document; give it one
        h.manifests[dupe.document_ref] = _manifest(dupe)
        out = _run(h.validator.evaluate(h.request(limit=4), "cred"))
        assert out.report.status == "completed"
        assert out.report.duplicate_count == 1
        assert len(out.documents) == 1

    def test_empty_retrieval_denied(self):
        h = Harness(docs=[])
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "missing_context"

    def test_candidate_limit_enforced(self):
        docs = [_doc() for _ in range(3)]
        h = Harness(docs=docs)
        policy = RetrievalPolicy(max_candidates=2)
        h.validator = RetrievalValidator(h.ports, policy=policy, clock=lambda: NOW)
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "candidate_limit"


class TestPrivacyClassificationSimilarity:
    def test_privacy_denial_blocks(self):
        h = Harness(privacy_ok=False)
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "privacy_denied"
        assert out.documents == ()

    def test_inconsistent_context_blocks(self):
        h = Harness(consistency_ok=False)
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "inconsistent_context"

    def test_non_benign_finding_blocks(self):
        h = Harness(
            classify_finding=DefensiveFinding(
                category=SecurityCategory.SUSPICIOUS_INPUT, confidence=0.9, origin="model"
            )
        )
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "context_needs_review"

    def test_low_confidence_finding_blocks(self):
        h = Harness(
            classify_finding=DefensiveFinding(
                category=SecurityCategory.BENIGN, confidence=0.1, origin="model"
            )
        )
        policy = RetrievalPolicy(minimum_classifier_confidence=0.5)
        h.validator = RetrievalValidator(h.ports, policy=policy, clock=lambda: NOW)
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "context_needs_review"

    def test_unavailable_classifier_fails_closed(self):
        h = Harness(
            classify_finding=DefensiveFinding(
                category=SecurityCategory.BENIGN, confidence=0.9, origin="unavailable"
            )
        )
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "classifier_unavailable"

    def test_mock_classifier_rejected_by_default(self):
        h = Harness(
            classify_finding=DefensiveFinding(
                category=SecurityCategory.BENIGN, confidence=0.9, origin="mock"
            )
        )
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "classifier_unavailable"

    def test_mock_classifier_allowed_when_policy_opts_in(self):
        h = Harness(
            classify_finding=DefensiveFinding(
                category=SecurityCategory.BENIGN, confidence=0.9, origin="mock"
            )
        )
        h.validator = RetrievalValidator(
            h.ports, policy=RetrievalPolicy(allow_mock_classifier=True), clock=lambda: NOW
        )
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "completed"
        assert out.report.classification_origin == "mock"

    def test_invalid_similarity_output_denied(self):
        async def bad_similarity(query, items):
            from knowledge_security.rag_security.retrieval_validator import (
                SimilarityAssessment,
            )

            return SimilarityAssessment(method="bad", document_refs=(), scores=())

        h = Harness(similarity=bad_similarity)
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "invalid_similarity"

    def test_low_similarity_omitted(self):
        async def zero_similarity(query, items):
            from knowledge_security.rag_security.retrieval_validator import (
                SimilarityAssessment,
            )

            return SimilarityAssessment(
                method="zero",
                document_refs=tuple(d.document_ref for d in items),
                scores=tuple(0.0 for _ in items),
            )

        h = Harness(similarity=zero_similarity)
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "missing_relevant_context"


class TestFailureModes:
    def test_identity_failure_is_unavailable(self):
        h = Harness(identify_fail=True)
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "unavailable"
        assert out.documents == ()

    def test_retrieval_failure_is_unavailable(self):
        h = Harness(retrieve_fail=True)
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "unavailable"
        assert out.documents == ()

    def test_publish_failure_marks_event_unavailable(self):
        h = Harness(publish_fail=True)
        out = _run(h.validator.evaluate(h.request(), "cred"))
        # Documents are withheld when the audit event cannot be published.
        assert out.report.status == "event_unavailable"
        assert out.documents == ()

    def test_timeout_returns_timeout_status(self):
        h = Harness()

        async def slow_identify(credential):
            await asyncio.sleep(60)
            return h.identity

        h.ports = RetrievalPorts(
            identify=slow_identify,
            authorize=h.ports.authorize,
            retrieve=h.ports.retrieve,
            manifest=h.ports.manifest,
            privacy=h.ports.privacy,
            classify=h.ports.classify,
            consistency=h.ports.consistency,
            similarity=h.ports.similarity,
            publish=h.ports.publish,
        )
        h.validator = RetrievalValidator(
            h.ports, policy=RetrievalPolicy(timeout_seconds=0.05), clock=lambda: NOW
        )
        out = _run(h.validator.evaluate(h.request(), "cred"))
        assert out.report.status == "timeout"
        assert out.documents == ()


class TestEmbeddingSimilarity:
    def test_cosine_scores_hand_verified(self):
        async def encode(texts):
            # deterministic fake encoder: bag-of-chars hashed dims
            vecs = []
            for t in texts:
                v = [0.0] * 8
                for ch in t:
                    v[ord(ch) % 8] += 1.0
                vecs.append(tuple(v))
            return tuple(vecs)

        sim = EmbeddingSimilarity(encode, "test-revision")
        docs = (_doc("aaa"), _doc("bbb"))
        out = _run(sim("aaa", docs))
        assert out.method == "cosine:test-revision"
        assert out.scores[0] > out.scores[1] >= 0.0
        assert all(0.0 <= s <= 1.0 for s in out.scores)

    def test_identical_texts_score_one(self):
        async def encode(texts):
            return tuple((1.0, 0.0) for _ in texts)

        sim = EmbeddingSimilarity(encode, "rev")
        out = _run(sim("q", (_doc("same"),)))
        assert out.scores[0] == pytest.approx(1.0)

    def test_invalid_embeddings_rejected(self):
        async def bad(texts):
            return ((1.0, 0.0), (float("nan"), 0.0))

        sim = EmbeddingSimilarity(bad, "rev")
        with pytest.raises(ValueError):
            _run(sim("q", (_doc("x"),)))

    def test_empty_revision_rejected(self):
        async def encode(texts):
            return tuple((1.0,) for _ in texts)

        with pytest.raises(ValueError):
            EmbeddingSimilarity(encode, "")

    def test_dimension_mismatch_rejected(self):
        async def encode(texts):
            return tuple((1.0, 0.0) if i == 0 else (1.0,) for i in range(len(texts)))

        sim = EmbeddingSimilarity(encode, "rev")
        with pytest.raises(ValueError):
            _run(sim("q", (_doc("x"),)))
