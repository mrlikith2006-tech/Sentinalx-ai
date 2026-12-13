"""Phase 4 multimodal API-contract QA: DTO schemas for text, image and
document validation reports — closed/frozen shapes, field bounds,
hash patterns, status/disposition enums and metadata-only exports.
"""
from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from backend.contracts.gateway import Evidence
from knowledge_security.multimodal.document_scanner import (
    DocumentAssessment,
    DocumentItem,
    DocumentScanReport,
    ImageExtraction,
    PageAssessment,
    ScannerConfig,
)
from knowledge_security.multimodal.image_validator import (
    ImageAssessment,
    ImageItem,
    ImageValidationReport,
)
from knowledge_security.multimodal.image_validator import (
    ValidatorConfig as ImageValidatorConfig,
)
from knowledge_security.multimodal.text_validator import (
    ItemAssessment,
    TextItem,
    TextValidationReport,
    TextValidationRequest,
)
from knowledge_security.multimodal.text_validator import (
    ValidatorConfig as TextValidatorConfig,
)

pytestmark = [pytest.mark.api_contract]

NOW = datetime(2025, 1, 1, tzinfo=UTC)
H = "a" * 64


def _report(**kw):
    base = {"assessment_id": uuid4(), "request_id": uuid4(),
            "organization_id": uuid4(), "assessed_at": NOW,
            "validator_version": "qa-v1", "status": "accepted",
            "confidence": 0.9, "items": (), "warnings": (),
            "summary": "qa"}
    base.update(kw)
    return TextValidationReport(**base)


class TestClosedSchemas:
    def test_all_dtos_frozen_and_forbid_extra(self):
        models = [TextItem, TextValidationRequest, ItemAssessment,
                  TextValidationReport, ImageItem, ImageAssessment,
                  ImageValidationReport, DocumentItem, PageAssessment,
                  ImageExtraction, DocumentAssessment, DocumentScanReport,
                  ScannerConfig, ImageValidatorConfig, TextValidatorConfig]
        for m in models:
            assert issubclass(m, Evidence), m.__name__
            cfg = m.model_config
            assert cfg.get("frozen") is True, m.__name__
            assert cfg.get("extra") == "forbid", m.__name__

    def test_unknown_field_rejected(self):
        with pytest.raises(ValidationError):
            TextItem(item_ref=uuid4(), text="x", bogus_field=1)
        with pytest.raises(ValidationError):
            DocumentItem(item_ref=uuid4(), data=b"x", evil=True)

    def test_text_item_length_bounds(self):
        with pytest.raises(ValidationError):
            TextItem(item_ref=uuid4(), text="")
        with pytest.raises(ValidationError):
            TextItem(item_ref=uuid4(), text="x" * 262145)

    def test_request_item_cap(self):
        items = tuple(TextItem(item_ref=uuid4(), text="x")
                      for _ in range(65))
        with pytest.raises(ValidationError):
            TextValidationRequest(request_id=uuid4(), agent_ref=uuid4(),
                                  purpose="qa", items=items)

    def test_hash_patterns_enforced(self):
        with pytest.raises(ValidationError):
            ItemAssessment(
                item_ref=uuid4(), status="accepted", format="plain",
                format_valid=True, language="en", language_confidence=0.9,
                language_supported=True, declared_language_match=None,
                entity_count=0, counts_by_type={}, sensitive_flag=False,
                threat_category=None, threat_confidence=0.0,
                threat_origin="model", consistency_flags=(),
                source_sha256="not-a-hash",
                normalized_sha256=H)

    def test_status_enums_closed(self):
        with pytest.raises(ValidationError):
            ItemAssessment(
                item_ref=uuid4(), status="totally_fine", format="plain",
                format_valid=True, language="en", language_confidence=0.9,
                language_supported=True, declared_language_match=None,
                entity_count=0, counts_by_type={}, sensitive_flag=False,
                threat_category=None, threat_confidence=0.0,
                threat_origin="model", consistency_flags=(),
                source_sha256=H, normalized_sha256=H)

    def test_confidence_bounds(self):
        with pytest.raises(ValidationError):
            _report(confidence=1.5)
        with pytest.raises(ValidationError):
            _report(confidence=float("nan"))

    def test_document_assessment_hash_patterns(self):
        with pytest.raises(ValidationError):
            DocumentAssessment(
                item_ref=uuid4(), status="accepted", disposition="accept",
                parse_status="parsed", detected_format="txt",
                declared_format_match=True, page_count=1, pages=(),
                extracted_characters=0, entity_count=0, counts_by_type={},
                images=(), metadata_keys=(), active_content_flags=(),
                privacy_classification="INTERNAL", risk_signals=(),
                confidence=0.9, document_sha256="zz")

    def test_scan_report_disposition_enum(self):
        with pytest.raises(ValidationError):
            DocumentScanReport(
                assessment_id=uuid4(), request_id=uuid4(),
                organization_id=uuid4(), assessed_at=NOW,
                scanner_version="qa", status="accepted",
                disposition="maybe", parse_status="parsed",
                documents=(), warnings=(), summary="s")

    def test_config_bounds(self):
        with pytest.raises(ValidationError):
            ScannerConfig(version="qa", max_bytes=0)
        with pytest.raises(ValidationError):
            ScannerConfig(version="qa", batch_limit=0)
        with pytest.raises(ValidationError):
            ScannerConfig(version="qa", timeout_seconds=0)
        with pytest.raises(ValidationError):
            ImageValidatorConfig(version="qa", max_frames=0)


class TestMetadataOnlyExports:
    def test_text_report_metadata_has_no_text(self):
        secret = "jane.doe@example.com"
        rep = _report(items=(ItemAssessment(
            item_ref=uuid4(), status="review_required", format="plain",
            format_valid=True, language="en", language_confidence=0.9,
            language_supported=True, declared_language_match=None,
            entity_count=1, counts_by_type={"EMAIL": 1},
            sensitive_flag=True, threat_category=None, threat_confidence=0.0,
            threat_origin="model", consistency_flags=(),
            source_sha256=H, normalized_sha256=H),),
            summary=f"contains {secret}")
        dumped = str(rep.report_metadata())
        assert secret not in dumped

    def test_scan_report_metadata_counts_only(self):
        doc = DocumentAssessment(
            item_ref=uuid4(), status="accepted", disposition="accept",
            parse_status="parsed", detected_format="txt",
            declared_format_match=True, page_count=1,
            pages=(PageAssessment(page=1, characters=10, entity_count=0,
                                  language="en", flags=()),),
            extracted_characters=10, entity_count=0, counts_by_type={},
            images=(ImageExtraction(index=0, format="PNG", status="accepted",
                                    sha256=H),),
            metadata_keys=("creator",), active_content_flags=(),
            privacy_classification="INTERNAL", risk_signals=(),
            confidence=0.9, document_sha256=H, text_sha256=H)
        rep = DocumentScanReport(
            assessment_id=uuid4(), request_id=uuid4(),
            organization_id=uuid4(), assessed_at=NOW,
            scanner_version="qa", status="accepted", disposition="accept",
            parse_status="parsed", documents=(doc,), warnings=(),
            summary="s")
        meta = rep.report_metadata()
        assert meta["document_count"] == 1
        assert "documents" in meta
        assert meta["documents"][str(doc.item_ref)]["entities"] == 0
