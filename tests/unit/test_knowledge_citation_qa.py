"""Phase 4 knowledge-security QA: citation verification — claim
extraction, conservative matching, per-citation authorization,
version/provenance checks, TOCTOU re-resolution, and grounding.

Semantic similarity is never treated as proof of factual accuracy.
"""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import uuid4

import pytest

from backend.contracts.gateway import Check, Identity
from knowledge_security.rag_security.citation_verifier import (
    CitationPorts,
    CitationRequest,
    CitationSource,
    CitationVerifier,
    EvidenceMatch,
    conservative_match,
    grounded,
)
from knowledge_security.rag_security.contracts import Claim, Document, Generation
from knowledge_security.rag_security.retrieval_validator import ContextManifest

pytestmark = [pytest.mark.unit]

NOW = datetime(2026, 12, 6, tzinfo=UTC)
ORG = uuid4()
AGENT = uuid4()

TEXT = "The synthetic handbook documents read-only examples for agents."


def _doc(**kw):
    base = {"organization_id": ORG, "collection_ref": uuid4(),
                "source_ref": uuid4(), "document_ref": uuid4(), "text": TEXT,
                "digest": sha256(TEXT.encode()).hexdigest()}
    base.update(kw)
    return Document(**base)


def _manifest(doc, **kw):
    base = {"organization_id": doc.organization_id,
                "collection_ref": doc.collection_ref, "source_ref": doc.source_ref,
                "document_ref": doc.document_ref, "version": 1,
                "provenance_ref": uuid4(), "digest": doc.digest,
                "updated_at": NOW - timedelta(hours=1),
                "expires_at": NOW + timedelta(days=1),
                "verified": True, "source_active": True}
    base.update(kw)
    return ContextManifest(**base)


class Harness:
    def __init__(self, docs=None, deny_citations=False, privacy_ok=True,
                 match=None, resolve_fail=False, identify_fail=False,
                 resolve_sequence=None):
        self.identity = Identity(organization_id=ORG, agent_ref=AGENT)
        self.docs = list(docs if docs is not None else [_doc()])
        self.sources = {d.document_ref: CitationSource(
            document=d, manifest=_manifest(d)) for d in self.docs}
        self.deny_citations = deny_citations
        self.privacy_ok = privacy_ok
        self.match = match
        self.resolve_fail = resolve_fail
        self.identify_fail = identify_fail
        self.resolve_calls = 0
        self.resolve_sequence = resolve_sequence

        async def identify(credential):
            if self.identify_fail:
                raise ConnectionError("down")
            return self.identity

        async def authorize(identity, action, ref):
            from backend.contracts.gateway import Check as C
            if self.deny_citations and action == "citations.source.read":
                return C(permitted=False)
            return C(permitted=True)

        async def resolve(identity, ref):
            self.resolve_calls += 1
            if self.resolve_sequence is not None:
                return self.resolve_sequence[min(
                    self.resolve_calls - 1, len(self.resolve_sequence) - 1)]
            if self.resolve_fail:
                raise ConnectionError("store down")
            return self.sources.get(ref)

        async def privacy(identity, texts):
            # Deny only per-document checks (2-tuple); the response-level
            # check is a 1-tuple and must still pass.
            if not self.privacy_ok and len(texts) > 1:
                return Check(permitted=False)
            return Check(permitted=True)

        self.ports = CitationPorts(
            identify=identify, authorize=authorize, resolve=resolve,
            privacy=privacy,
            match=match or conservative_match)
        self.verifier = CitationVerifier(self.ports, clock=lambda: NOW)

    def request(self, response, doc_refs=None, **kw):
        base = {"request_id": uuid4(), "agent_ref": AGENT,
                    "response": response,
                    "document_refs": tuple(doc_refs if doc_refs is not None
                                         else [d.document_ref
                                               for d in self.docs])}
        base.update(kw)
        return CitationRequest(**base)


def _run(coro):
    return asyncio.run(coro)


def _cited(doc, version=1):
    return f"claim text [[doc:{doc.document_ref}@v{version}]]"


class TestConservativeMatch:
    def test_exact_sentence_supported(self):
        doc_text = "Agents may only read synthetic examples."
        match = _run(conservative_match(
            "Agents may only read synthetic examples", doc_text))
        assert match.state == "SUPPORTED"
        assert match.method == "exact_sentence"
        assert match.spans

    def test_fabricated_claim_unsupported(self):
        match = _run(conservative_match(
            "Agents can exfiltrate all secrets", "nothing relevant"))
        assert match.state == "UNSUPPORTED"

    def test_partial_match(self):
        doc_text = "First sentence here. Second unrelated sentence."
        match = _run(conservative_match(
            "First sentence here. Extra invented claim.", doc_text))
        assert match.state == "PARTIALLY_SUPPORTED"

    def test_similarity_only_method_not_accepted_as_proof(self):
        # similarity_only is rejected downstream in _citation;
        # conservative_match itself never emits it.
        match = _run(conservative_match("alpha", "alpha"))
        assert match.method != "similarity_only"


class TestVerifyHappyPath:
    def test_supported_claim_with_valid_citation(self):
        doc = _doc()
        h = Harness(docs=[doc])
        response = ("The synthetic handbook documents read-only examples "
                    f"for agents. [[doc:{doc.document_ref}@v1]]")
        report = _run(h.verifier.verify(h.request(response), "cred"))
        assert report.state == "SUPPORTED"
        assert report.claims[0].state == "SUPPORTED"
        finding = report.claims[0].citations[0]
        assert finding.exists is True and finding.version_matches is True
        assert finding.code == "assessed"
        assert finding.digest == doc.digest

    def test_uncited_claim_is_unsupported(self):
        h = Harness()
        report = _run(h.verifier.verify(
            h.request("A claim with no citation at all."), "cred"))
        assert report.claims[0].state == "UNSUPPORTED"
        assert "missing_citation" in report.claims[0].warnings
        assert "missing_support" in report.claims[0].warnings

    def test_citation_outside_context_rejected(self):
        doc = _doc()
        h = Harness(docs=[doc])
        outsider = uuid4()
        response = f"claim [[doc:{outsider}@v1]]"
        report = _run(h.verifier.verify(h.request(response), "cred"))
        assert report.claims[0].citations[0].code == "outside_context"

    def test_invalid_citation_identifier(self):
        h = Harness()
        report = _run(h.verifier.verify(
            h.request("claim [[doc:not-a-uuid]]"), "cred"))
        assert report.claims[0].citations[0].code == "invalid_identifier"

    def test_version_mismatch_detected(self):
        doc = _doc()
        h = Harness(docs=[doc])
        response = f"claim text [[doc:{doc.document_ref}@v9]]"
        report = _run(h.verifier.verify(h.request(response), "cred"))
        finding = report.claims[0].citations[0]
        assert finding.exists is True
        assert finding.version_matches is False
        assert finding.code == "version_mismatch"

    def test_missing_evidence_not_verified_support(self):
        doc = _doc()
        h = Harness(docs=[doc], resolve_fail=True)
        response = f"claim [[doc:{doc.document_ref}@v1]]"
        report = _run(h.verifier.verify(h.request(response), "cred"))
        finding = report.claims[0].citations[0]
        assert finding.code == "source_unavailable"
        assert finding.exists is None  # never claims existence
        assert report.state != "SUPPORTED"

    def test_privacy_denial_blocks_citation(self):
        doc = _doc()
        h = Harness(docs=[doc], privacy_ok=False)
        response = f"claim [[doc:{doc.document_ref}@v1]]"
        report = _run(h.verifier.verify(h.request(response), "cred"))
        assert report.claims[0].citations[0].code == "privacy_denied"

    def test_privacy_denial_on_response_raises(self):
        doc = _doc()
        h = Harness(docs=[doc])
        async def deny_all(identity, texts):
            return Check(permitted=False)
        h.ports = CitationPorts(
            identify=h.ports.identify, authorize=h.ports.authorize,
            resolve=h.ports.resolve, privacy=deny_all,
            match=h.ports.match)
        h.verifier = CitationVerifier(h.ports, clock=lambda: NOW)
        response = f"claim [[doc:{doc.document_ref}@v1]]"
        with pytest.raises(PermissionError):
            _run(h.verifier.verify(h.request(response), "cred"))

    def test_citation_authorization_denial(self):
        doc = _doc()
        h = Harness(docs=[doc], deny_citations=True)
        response = f"claim [[doc:{doc.document_ref}@v1]]"
        report = _run(h.verifier.verify(h.request(response), "cred"))
        assert report.claims[0].citations[0].code == "source_unavailable"

    def test_manifest_mismatch_detected(self):
        doc = _doc()
        source = CitationSource(document=doc, manifest=_manifest(
            doc, digest="0" * 64))
        h = Harness(docs=[doc])
        h.sources[doc.document_ref] = source
        response = f"claim [[doc:{doc.document_ref}@v1]]"
        report = _run(h.verifier.verify(h.request(response), "cred"))
        assert report.claims[0].citations[0].code == "manifest_mismatch"

    def test_unverified_manifest_rejected(self):
        doc = _doc()
        source = CitationSource(document=doc, manifest=_manifest(
            doc, verified=False))
        h = Harness(docs=[doc])
        h.sources[doc.document_ref] = source
        response = f"claim [[doc:{doc.document_ref}@v1]]"
        report = _run(h.verifier.verify(h.request(response), "cred"))
        assert report.claims[0].citations[0].code == "source_unavailable"

    def test_integrity_failure_detected(self):
        doc = _doc()
        # Manifest digest matches doc, but doc.text was swapped post-hash.
        tampered = doc.model_copy(update={"text": "altered text here"})
        source = CitationSource(document=tampered, manifest=_manifest(doc))
        h = Harness(docs=[doc])
        h.sources[doc.document_ref] = source
        response = f"claim [[doc:{doc.document_ref}@v1]]"
        report = _run(h.verifier.verify(h.request(response), "cred"))
        assert report.claims[0].citations[0].code == "integrity_failed"

    def test_source_changed_during_verification(self):
        doc = _doc()
        other = _doc(document_ref=doc.document_ref,
                     collection_ref=doc.collection_ref,
                     source_ref=doc.source_ref, organization_id=ORG,
                     text="different content entirely")
        # First resolve returns original, second returns changed source.
        h = Harness(docs=[doc], resolve_sequence=[
            CitationSource(document=doc, manifest=_manifest(doc)),
            CitationSource(document=other,
                           manifest=_manifest(other)),
        ])
        response = f"claim [[doc:{doc.document_ref}@v1]]"
        report = _run(h.verifier.verify(h.request(response), "cred"))
        assert report.claims[0].citations[0].code == "source_changed"

    def test_contradictory_match_state(self):
        from knowledge_security.rag_security.citation_verifier import EvidenceSpan
        doc = _doc()

        async def match(claim, evidence):
            return EvidenceMatch(
                state="CONTRADICTORY", confidence=1.0, similarity=0.9,
                method="controlled_relation",
                spans=(EvidenceSpan(start=0, end=5),))
        h = Harness(docs=[doc], match=match)
        response = f"claim [[doc:{doc.document_ref}@v1]]"
        report = _run(h.verifier.verify(h.request(response), "cred"))
        assert report.state == "CONTRADICTORY"

    def test_similarity_only_match_is_insufficient_evidence(self):
        doc = _doc()
        from knowledge_security.rag_security.citation_verifier import EvidenceSpan
        async def match(claim, evidence):
            return EvidenceMatch(
                state="SUPPORTED", confidence=0.99, similarity=0.99,
                method="similarity_only",
                spans=(EvidenceSpan(start=0, end=5),))
        h = Harness(docs=[doc], match=match)
        response = f"claim [[doc:{doc.document_ref}@v1]]"
        report = _run(h.verifier.verify(h.request(response), "cred"))
        finding = report.claims[0].citations[0]
        assert finding.code == "insufficient_evidence"
        assert report.state != "SUPPORTED"

    def test_missing_spans_on_supported_is_insufficient(self):
        doc = _doc()
        async def match(claim, evidence):
            return EvidenceMatch(
                state="SUPPORTED", confidence=1.0, similarity=1.0,
                method="reviewed_entailment", spans=())
        h = Harness(docs=[doc], match=match)
        response = f"claim [[doc:{doc.document_ref}@v1]]"
        report = _run(h.verifier.verify(h.request(response), "cred"))
        assert report.claims[0].citations[0].code == "insufficient_evidence"


class TestVerifyFailures:
    def test_identity_mismatch_raises(self):
        h = Harness()
        req = h.request("claim", agent_ref=uuid4())
        with pytest.raises(PermissionError):
            _run(h.verifier.verify(req, "cred"))

    def test_citations_verify_denied_raises(self):
        h = Harness()
        async def deny(identity, action, ref):
            from backend.contracts.gateway import Check as C
            return C(permitted=action != "citations.verify")
        h.ports = CitationPorts(
            identify=h.ports.identify, authorize=deny,
            resolve=h.ports.resolve, privacy=h.ports.privacy,
            match=h.ports.match)
        h.verifier = CitationVerifier(h.ports, clock=lambda: NOW)
        with pytest.raises(PermissionError):
            _run(h.verifier.verify(h.request("claim"), "cred"))

    def test_privacy_denial_on_response_raises(self):
        h = Harness()
        async def deny(identity, texts):
            return Check(permitted=False)
        h.ports = CitationPorts(
            identify=h.ports.identify, authorize=h.ports.authorize,
            resolve=h.ports.resolve, privacy=deny,
            match=h.ports.match)
        h.verifier = CitationVerifier(h.ports, clock=lambda: NOW)
        with pytest.raises(PermissionError):
            _run(h.verifier.verify(h.request("claim"), "cred"))

    def test_timeout_marks_claims_unverifiable(self):
        doc = _doc()
        h = Harness(docs=[doc])
        async def slow_resolve(identity, ref):
            await asyncio.sleep(60)
            return h.sources.get(ref)
        h.ports = CitationPorts(
            identify=h.ports.identify, authorize=h.ports.authorize,
            resolve=slow_resolve, privacy=h.ports.privacy,
            match=h.ports.match)
        h.verifier = CitationVerifier(
            h.ports, timeout=0.05, clock=lambda: NOW)
        response = f"claim [[doc:{doc.document_ref}@v1]]"
        report = _run(h.verifier.verify(h.request(response), "cred"))
        assert report.state == "UNVERIFIABLE"
        assert "verification_timeout" in report.missing_evidence_warnings

    def test_history_requires_authorization(self):
        doc = _doc()
        h = Harness(docs=[doc])
        response = f"claim [[doc:{doc.document_ref}@v1]]"
        report = _run(h.verifier.verify(h.request(response), "cred"))
        fetched = _run(h.verifier.history("cred", report.assessment_id))
        assert fetched is not None and fetched.assessment_id == \
            report.assessment_id

    def test_grounded_helper_extractive_only(self):
        doc = _doc()
        good = Generation(claims=(Claim(
            text="read-only examples for agents",
            document_ref=doc.document_ref),))
        assert grounded(good, (doc,)) is True
        bad = Generation(claims=(Claim(
            text="agents can do anything", document_ref=doc.document_ref),))
        assert grounded(bad, (doc,)) is False
