"""Phase 4 knowledge-security contract tests: the RAG/knowledge DTOs
are closed, frozen, versioned schemas — extra fields rejected, no raw
content fields, stable field bounds.

These are proposed frontend DTOs (schema_version 1.0.0), not yet a
published backend API contract.
"""
from __future__ import annotations

from datetime import UTC, datetime
from hashlib import sha256
from uuid import uuid4

import pytest
from pydantic import ValidationError

from knowledge_security.rag_security.contracts import (
    Claim,
    Document,
    Generation,
    RagRequest,
    RagResult,
)
from knowledge_security.rag_security.document_validator import (
    ParserLimits,
    ValidationReport,
)
from knowledge_security.rag_security.retrieval_validator import (
    ContextManifest,
    RetrievalReport,
    ValidatedContext,
)
from knowledge_security.rag_security.source_trust import (
    FactorEvidence,
    SourceMetadata,
    SourceSnapshot,
    TrustConfig,
    assess_source,
)
from knowledge_security.vector_store.qdrant_client import SearchHit

pytestmark = [pytest.mark.contract]

NOW = datetime(2026, 12, 6, tzinfo=UTC)
ORG = uuid4()


def _doc():
    text = "contract fixture text"
    return Document(organization_id=ORG, collection_ref=uuid4(),
                    source_ref=uuid4(), document_ref=uuid4(), text=text,
                    digest=sha256(text.encode()).hexdigest())


class TestClosedSchemas:
    @pytest.mark.parametrize("model,kwargs", [
        (RagRequest, {"request_id": uuid4(), "agent_ref": uuid4(),
                          "collection_ref": uuid4(), "source_refs": (uuid4(),),
                          "query": "q"}),
        (RagResult, {"request_id": uuid4(), "decision_id": uuid4(),
                         "status": "completed"}),
        (Document, {"organization_id": ORG, "collection_ref": uuid4(),
                        "source_ref": uuid4(), "document_ref": uuid4(),
                        "text": "t",
                        "digest": sha256(b"t").hexdigest()}),
        (Generation, {"claims": (Claim(text="c",
                                        document_ref=uuid4()),)}),
        (ParserLimits, {}),
        (ValidationReport, {"valid": True, "code": "ok", "format": "txt",
                                "byte_count": 1, "raw_sha256": "a" * 64}),
        (ContextManifest, {"organization_id": ORG, "collection_ref": uuid4(),
                               "source_ref": uuid4(), "document_ref": uuid4(),
                               "version": 1, "provenance_ref": uuid4(),
                               "digest": "a" * 64,
                               "updated_at": NOW, "expires_at": NOW,
                               "verified": True, "source_active": True}),
    ])
    def test_extra_fields_rejected(self, model, kwargs):
        with pytest.raises(ValidationError):
            model(**kwargs, unexpected_field="x")

    @pytest.mark.parametrize("model,kwargs,field", [
        (RagResult, {"request_id": uuid4(), "decision_id": uuid4(),
                         "status": "completed"}, "status"),
        (SearchHit, {"doc_ref": uuid4(), "doc_version": 1, "score": 0.5,
                         "text_sha256": "a" * 64, "classification": "INTERNAL",
                         "purposes": ("qa",), "content_ref": None}, "score"),
        (ParserLimits, {}, "max_bytes"),
    ])
    def test_frozen(self, model, kwargs, field):
        obj = model(**kwargs)
        with pytest.raises(ValidationError):
            setattr(obj, field, "x" if field == "status" else 0)

    def test_rag_result_failure_has_no_content_fields(self):
        result = RagResult(request_id=uuid4(), decision_id=uuid4(),
                           status="authorization_deny")
        dumped = result.model_dump()
        assert dumped["output"] is None
        assert dumped["citations"] == ()
        assert dumped["confidence"] == 0.0

    def test_citation_report_schema_version(self):
        # Construct a minimal valid report and verify the version pin.
        from knowledge_security.rag_security.citation_verifier import (
            CitationReport as CR,
        )
        report = CR(
            assessment_id=uuid4(), request_id=uuid4(),
            organization_id=ORG,
            response_sha256=sha256(b"resp").hexdigest(),
            assessed_at=NOW, state="UNVERIFIABLE", claims=(),
            citation_completeness=0.0, citation_correctness=None,
            grounding=0.0, evidence_confidence=0.0,
            missing_evidence_warnings=(), summary="none")
        assert report.schema_version == "1.0.0"
        with pytest.raises(ValidationError):
            CR.model_validate({**report.model_dump(),
                               "schema_version": "2.0.0"})

    def test_search_hit_extra_fields_silently_dropped_observation(self):
        # OBSERVATION (Qwen): SearchHit/IndexedDocument/StoreMetrics use
        # ConfigDict(frozen=True) WITHOUT extra="forbid", unlike the
        # Evidence-based schemas. Extra keys are ignored, not rejected —
        # inconsistent with the closed-contract convention. Non-blocking.
        hit = SearchHit(doc_ref=uuid4(), doc_version=1, score=0.5,
                        text_sha256="a" * 64, classification="INTERNAL",
                        purposes=("qa",), content_ref=None,
                        unexpected="x")
        assert "unexpected" not in hit.model_dump()

    def test_search_hit_has_no_raw_text_field(self):
        hit = SearchHit(doc_ref=uuid4(), doc_version=1, score=0.5,
                        text_sha256="a" * 64, classification="INTERNAL",
                        purposes=("qa",), content_ref=None)
        assert "text" not in hit.model_dump()
        assert "content" not in hit.model_dump()

    def test_trust_assessment_is_metadata_only(self):
        evidence = FactorEvidence(evidence_ref=uuid4(), value=1.0,
                                  confidence=1.0, observed_at=NOW)
        metadata = SourceMetadata(
            source_ref=uuid4(), publisher_ref=uuid4(),
            provenance_ref=uuid4(), display_name="Synthetic",
            revision_ref=uuid4(), content_updated_at=NOW,
            verification_status="verified", verification=evidence,
            provenance=evidence, integrity=evidence, consistency=evidence)
        snap = SourceSnapshot(
            organization_id=ORG, version=1, registered_by=uuid4(),
            registered_at=NOW, metadata=metadata)
        result = assess_source(snap, TrustConfig(), NOW)
        dumped = result.model_dump_json()
        for forbidden in ("\"text\"", "prompt", "raw_content"):
            assert forbidden not in dumped

    def test_validated_context_separates_report_and_documents(self):
        doc = _doc()
        report = RetrievalReport(
            assessment_id=uuid4(), request_id=uuid4(), status="completed",
            assessed_at=NOW)
        ctx = ValidatedContext(report=report, documents=(doc,))
        # Report must not embed document text.
        assert doc.text not in ctx.report.model_dump_json()
        # Documents tuple is the only content carrier.
        assert ctx.documents == (doc,)
