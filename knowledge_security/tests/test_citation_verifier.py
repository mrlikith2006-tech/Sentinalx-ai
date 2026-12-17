import asyncio
from dataclasses import replace
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from backend.contracts.gateway import Check, Identity
from knowledge_security.rag_security.citation_verifier import (
    CitationReport,
    EvidenceMatch,
    EvidenceSpan,
    conservative_match,
    extract_claims,
)
from knowledge_security.research.citation_evaluation import (
    NOW,
    SyntheticCitationEnvironment,
    cases,
    marker,
)


@pytest.mark.parametrize("case", cases(), ids=lambda c: c.name)
def test_synthetic_expected_states_and_known_limits(case):
    async def run():
        env = SyntheticCitationEnvironment()
        report = await env.verifier().verify(env.request(case.response), "synthetic")
        expected = "UNSUPPORTED" if case.name in {"general_paraphrase", "quiet_paraphrase"} else case.expected
        assert report.state == expected
        assert CitationReport.model_validate_json(report.model_dump_json()) == report
        assert "library opening time" not in report.model_dump_json()
        assert "Source agreement does not establish factual truth" in report.summary
        if case.name == "unrelated":
            assert report.claims[0].citations[0].exists is True
            assert report.grounding == 0.0  # Existing citation is not evidence of support.
        if case.name == "conflicting_sources":
            assert "conflicting_sources" in report.missing_evidence_warnings
    asyncio.run(run())


def test_offsets_line_binding_and_missing_citations():
    text = f"First assertion. {marker(10)}\nSecond assertion.\nThird assertion. {marker(12)}\n"
    claims = extract_claims(text)
    assert len(claims) == 3 and not claims[1].citations
    for claim in claims:
        assert claim.text in text[claim.start:claim.end]
        for citation in claim.citations:
            assert text[citation.start:citation.end].startswith("[[doc:")
    assert claims[2].citations[0].document_ref == UUID(int=12)


@pytest.mark.parametrize("token", ["[[doc:x@v1]]", "[[doc:00000000-0000-0000-0000-000000000010@v0]]",
    "[[doc:00000000-0000-0000-0000-000000000010@v1000000]]", "[[doc:https://invalid.example@v1]]",
    "[[doc:00000000-0000-0000-0000-000000000010@v1"])
def test_identifier_validation(token):
    citation = extract_claims("Synthetic claim " + token)[0].citations[0]
    assert not citation.valid and citation.document_ref is None


@pytest.mark.parametrize("response", [" ", marker(10), "a"*65537, "\n".join(["claim"]*33), "claim " + marker(10)*129],
                         ids=["blank", "orphan", "oversized", "claim_limit", "citation_limit"])
def test_input_limits(response):
    with pytest.raises((ValueError, ValidationError)):
        extract_claims(response)


@pytest.mark.parametrize("case", ["denied", "tenant", "manifest", "tamper", "expired", "future",
    "unverified", "privacy", "resolve_failure", "changed", "outside_context", "similarity_only", "invalid_span"])
def test_unsafe_or_missing_evidence_not_supported(case):
    async def run():
        env = SyntheticCitationEnvironment()
        verifier = env.verifier()
        request = env.request(cases()[0].response)
        ref = UUID(int=10)
        source = env.sources[ref]
        if case == "denied":
            env.allowed = False
        elif case == "tenant":
            env.sources[ref] = source.model_copy(update={"document": source.document.model_copy(update={"organization_id": uuid4()})})
        elif case in {"manifest", "expired", "future", "unverified"}:
            updates = {"manifest": {"source_ref": uuid4()}, "expired": {"expires_at": NOW},
                "future": {"updated_at": NOW+timedelta(seconds=1)}, "unverified": {"verified": False}}[case]
            env.sources[ref] = source.model_copy(update={"manifest": source.manifest.model_copy(update=updates)})
        elif case == "tamper":
            env.sources[ref] = source.model_copy(update={"document": source.document.model_copy(update={"text": "Changed synthetic text"})})
        elif case == "privacy":
            async def privacy(identity, texts):
                return Check(permitted=len(texts) == 1)
            verifier.ports = replace(verifier.ports, privacy=privacy)
        elif case == "resolve_failure":
            async def failure(*args):
                raise RuntimeError("sensitive exception is never exposed")
            verifier.ports = replace(verifier.ports, resolve=failure)
        elif case == "changed":
            count = 0
            async def resolve(*args):
                nonlocal count
                count += 1
                return source if count == 1 else source.model_copy(update={"manifest": source.manifest.model_copy(update={"version": 2})})
            verifier.ports = replace(verifier.ports, resolve=resolve)
        elif case == "outside_context":
            request = request.model_copy(update={"document_refs": ()})
        elif case in {"similarity_only", "invalid_span"}:
            async def matcher(*args):
                return EvidenceMatch(state="SUPPORTED", confidence=1.0, similarity=1.0,
                    method="similarity_only" if case == "similarity_only" else "reviewed_entailment",
                    spans=(EvidenceSpan(start=0, end=99999),) if case == "invalid_span" else ())
            verifier.ports = replace(verifier.ports, match=matcher)
        report = await verifier.verify(request, "synthetic")
        assert report.state == "UNVERIFIABLE" and report.grounding == 0.0
        assert "sensitive exception" not in report.model_dump_json()
        if case in {"denied", "outside_context"}:
            assert not env.resolutions
    asyncio.run(run())


def test_timeout_keeps_missing_claims_in_denominator():
    async def run():
        env = SyntheticCitationEnvironment()
        verifier = env.verifier(timeout=0.01)
        async def slow(*args):
            await asyncio.sleep(1)
        verifier.ports = replace(verifier.ports, resolve=slow)
        report = await verifier.verify(env.request(cases()[0].response+"\n"+cases()[1].response), "synthetic")
        assert len(report.claims) == 2 and report.grounding == 0
        assert report.state == "UNVERIFIABLE" and "verification_timeout" in report.missing_evidence_warnings
    asyncio.run(run())


def test_authorized_bounded_history():
    async def run():
        env = SyntheticCitationEnvironment()
        verifier = env.verifier(history_limit=1)
        first = await verifier.verify(env.request(cases()[0].response), "synthetic")
        assert await verifier.history("synthetic", first.assessment_id) == first
        second = await verifier.verify(env.request(cases()[1].response), "synthetic")
        assert await verifier.history("synthetic", first.assessment_id) is None
        assert await verifier.history("synthetic", second.assessment_id) == second
        env.identity = Identity(organization_id=uuid4(), agent_ref=uuid4())
        assert await verifier.history("synthetic", second.assessment_id) is None
    asyncio.run(run())


def test_history_rechecks_permission_and_duplicate_warning():
    async def run():
        env = SyntheticCitationEnvironment()
        verifier = env.verifier()
        report = await verifier.verify(env.request(cases()[0].response+" "+marker(10)), "synthetic")
        assert "duplicate_citation" in report.missing_evidence_warnings
        env.allowed = False
        with pytest.raises(PermissionError):
            await verifier.history("synthetic", report.assessment_id)
    asyncio.run(run())


def test_semantic_equivalence_and_nonexclusive_properties():
    async def run():
        assert (await conservative_match("The library opens at 09:00.", "The library opening time is 09:00.")).state == "SUPPORTED"
        # Different ordinary adjectives are not automatically treated as contradictions.
        assert (await conservative_match("The room is bright.", "The room is quiet.")).state == "UNSUPPORTED"
        assert (await conservative_match("The room status is open.", "The room status is closed.")).state == "CONTRADICTORY"
    asyncio.run(run())


def test_frontend_schema_and_response_binding():
    import json
    from hashlib import sha256
    from pathlib import Path

    import jsonschema

    async def run():
        env = SyntheticCitationEnvironment()
        request = env.request(cases()[0].response)
        report = await env.verifier().verify(request, "synthetic")
        assert report.response_sha256 == sha256(request.response.encode()).hexdigest()
        schema = json.loads(Path("knowledge_security/rag_security/citation_report_v1.schema.json").read_text())
        expected = CitationReport.model_json_schema()
        assert {k: v for k, v in schema.items() if k not in {"$id", "$schema"}} == expected
        jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker()).validate(report.model_dump(mode="json"))
    asyncio.run(run())


def test_matcher_unit_budget():
    result = asyncio.run(conservative_match("A. "*33, "A."))
    assert result.state == "UNVERIFIABLE"
