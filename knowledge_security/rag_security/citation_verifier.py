import asyncio
import math
import re
import unicodedata
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from typing import Literal
from uuid import UUID, uuid4

from pydantic import AwareDatetime, Field

from backend.contracts.gateway import Check, Evidence, Identity

from .contracts import Document, Generation
from .retrieval_validator import ContextManifest, relevance

AssessmentState = Literal["SUPPORTED", "PARTIALLY_SUPPORTED", "UNSUPPORTED", "CONTRADICTORY", "UNVERIFIABLE"]


class CitationRequest(Evidence):
    request_id: UUID
    agent_ref: UUID
    response: str = Field(min_length=1, max_length=65536)
    # A candidate set, not an access grant. Every reference is authorized independently.
    document_refs: tuple[UUID, ...] = Field(max_length=64)


class CitationIdentifier(Evidence):
    start: int
    end: int
    document_ref: UUID | None = None
    version: int | None = None
    valid: bool


class ExtractedClaim(Evidence):
    index: int
    start: int
    end: int
    text: str = Field(min_length=1, max_length=4096)
    citations: tuple[CitationIdentifier, ...]


class CitationSource(Evidence):
    document: Document
    manifest: ContextManifest


class EvidenceSpan(Evidence):
    start: int = Field(ge=0)
    end: int = Field(gt=0)


class EvidenceMatch(Evidence):
    state: AssessmentState
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    similarity: float = Field(ge=0, le=1, allow_inf_nan=False)
    method: Literal["exact_sentence", "controlled_relation", "reviewed_entailment", "no_match", "similarity_only"]
    spans: tuple[EvidenceSpan, ...] = Field(default=(), max_length=64)


class CitationFinding(Evidence):
    citation: CitationIdentifier
    exists: bool | None = None
    version_matches: bool | None = None
    state: AssessmentState = "UNVERIFIABLE"
    code: str
    confidence: float = 0.0
    similarity: float | None = None
    method: str | None = None
    source_ref: UUID | None = None
    provenance_ref: UUID | None = None
    digest: str | None = None
    spans: tuple[EvidenceSpan, ...] = ()


class ClaimFinding(Evidence):
    index: int
    start: int
    end: int
    state: AssessmentState
    confidence: float
    citations: tuple[CitationFinding, ...]
    warnings: tuple[str, ...]


class CitationReport(Evidence):
    """Proposed frontend DTO v1.0.0; not a published backend API contract.

    Offsets identify the caller's original response; no text or HTML is stored.
    """
    schema_version: Literal["1.0.0"] = "1.0.0"
    assessment_id: UUID
    request_id: UUID
    organization_id: UUID
    response_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    assessed_at: AwareDatetime
    state: AssessmentState
    claims: tuple[ClaimFinding, ...]
    citation_completeness: float = Field(ge=0, le=1, allow_inf_nan=False)
    citation_correctness: float | None = Field(ge=0, le=1, allow_inf_nan=False)
    grounding: float = Field(ge=0, le=1, allow_inf_nan=False)
    evidence_confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    missing_evidence_warnings: tuple[str, ...]
    summary: str


def extract_claims(response: str) -> tuple[ExtractedClaim, ...]:
    """One nonempty line is a claim unit; markers bind only to their own line."""
    if not response.strip() or len(response) > 65536:
        raise ValueError("invalid_response")
    claims = []
    offset = 0
    count = 0
    marker = re.compile(r"\[\[doc:(.*?)(?:\]\]|$)")
    for line in response.splitlines(keepends=True):
        citations = []
        spans = []
        for match in marker.finditer(line.rstrip("\r\n")):
            identifier = None
            version = None
            valid = False
            if match.group(0).endswith("]]"):
                parts = re.fullmatch(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})@v([1-9][0-9]{0,5})", match.group(1))
                if parts:
                    identifier, version, valid = UUID(parts[1]), int(parts[2]), True
            citations.append(CitationIdentifier(start=offset+match.start(), end=offset+match.end(),
                document_ref=identifier, version=version, valid=valid))
            spans.append((match.start(), match.end()))
        count += len(citations)
        if count > 128:
            raise ValueError("citation_limit")
        text = line
        for start, end in reversed(spans):
            text = text[:start] + " " + text[end:]
        text = text.strip()
        if text:
            if len(claims) >= 32:
                raise ValueError("claim_limit")
            claims.append(ExtractedClaim(index=len(claims), start=offset, end=offset+len(line.rstrip("\r\n")),
                                         text=text, citations=tuple(citations)))
        elif citations:
            raise ValueError("orphan_citation")
        offset += len(line)
    if not claims:
        raise ValueError("missing_claims")
    return tuple(claims)


def _normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold().split()).rstrip(".!?")


def _units(text: str):
    # Deliberately small syntax, not general sentence parsing or NLI.
    return [(m.start(), m.end(), m.group()) for m in re.finditer(r"[^.!?\n]+(?:[.!?]|$)", text) if m.group().strip()]


def _relation(text: str):
    normalized = _normalized(text)
    alias = re.fullmatch(r"(.{1,80}?) (opens|closes) at (.+)", normalized)
    if alias:
        normalized = f"{alias[1]} {'opening time' if alias[2] == 'opens' else 'closing time'} is {alias[3]}"
    match = re.fullmatch(r"(.{1,80}?) (opening time|closing time|capacity|catalogue code|status) is (.+)", normalized)
    if not match:
        return None
    subject, relation, value = match.groups()
    patterns = {"opening time": r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", "closing time": r"(?:[01][0-9]|2[0-3]):[0-5][0-9]",
                "capacity": r"[0-9]{1,6}", "catalogue code": r"[a-z0-9-]{1,32}", "status": r"open|closed"}
    return (subject, relation, value) if re.fullmatch(patterns[relation], value) else None


async def conservative_match(claim: str, evidence: str) -> EvidenceMatch:
    """Exact sentence and bounded functional-relation matching, not truth proof."""
    claims = _units(claim)
    units = _units(evidence)
    if len(claims) > 32 or len(units) > 256:
        return EvidenceMatch(state="UNVERIFIABLE", confidence=0.0, similarity=0.0, method="no_match")
    supported = 0
    contradictions = False
    spans = []
    relation_used = False
    for _, _, part in claims:
        proposition = _relation(part)
        matched = False
        for start, end, sentence in units:
            other = _relation(sentence)
            if proposition and other and proposition[:2] == other[:2]:
                relation_used = True
                if proposition[2] != other[2]:
                    contradictions = True
                    spans.append(EvidenceSpan(start=start, end=end))
            if _normalized(part) == _normalized(sentence) or (proposition is not None and proposition == other):
                matched = True
                spans.append(EvidenceSpan(start=start, end=end))
        supported += int(matched)
    state = "CONTRADICTORY" if contradictions else "SUPPORTED" if claims and supported == len(claims) else "PARTIALLY_SUPPORTED" if supported else "UNSUPPORTED"
    return EvidenceMatch(state=state, confidence=1.0 if state in {"SUPPORTED", "CONTRADICTORY"} else 0.5 if supported else 0.0,
        similarity=relevance(claim, evidence), method="controlled_relation" if relation_used else "exact_sentence" if supported else "no_match",
        spans=tuple(spans[:64]))


@dataclass(frozen=True)
class CitationPorts:
    identify: Callable[[str], Awaitable[Identity]]
    authorize: Callable[[Identity, str, UUID], Awaitable[Check]]
    resolve: Callable[[Identity, UUID], Awaitable[CitationSource | None]]
    privacy: Callable[[Identity, tuple[str, ...]], Awaitable[Check]]
    match: Callable[[str, str], Awaitable[EvidenceMatch]] = conservative_match


class CitationVerifier:
    def __init__(self, ports: CitationPorts, *, timeout: float = 3.0, history_limit: int = 256,
                 clock: Callable[[], datetime] = lambda: datetime.now(UTC)):
        if not math.isfinite(timeout) or not 0 < timeout <= 30 or not 1 <= history_limit <= 4096:
            raise ValueError("invalid_limits")
        self.ports, self.timeout, self.history_limit, self.clock = ports, timeout, history_limit, clock
        self._history: OrderedDict[tuple[UUID, UUID], CitationReport] = OrderedDict()

    async def _grant(self, identity, action, ref):
        grant = Check.model_validate(await self.ports.authorize(identity, action, ref))
        if not grant.permitted:
            raise PermissionError("citation_access_denied")

    async def _citation(self, identity, request, claim, citation):
        base = dict(citation=citation)
        if not citation.valid:
            return CitationFinding(**base, code="invalid_identifier")
        if citation.document_ref not in request.document_refs:
            return CitationFinding(**base, code="outside_context")
        try:
            await self._grant(identity, "citations.source.read", citation.document_ref)
            raw = await self.ports.resolve(identity, citation.document_ref)
            if raw is None:
                return CitationFinding(**base, code="source_unavailable")
            source = CitationSource.model_validate(raw)
            doc, manifest = source.document, source.manifest
            if doc.organization_id != identity.organization_id or doc.document_ref != citation.document_ref:
                return CitationFinding(**base, code="source_unavailable")
            if any(getattr(doc, f) != getattr(manifest, f) for f in ("organization_id", "document_ref", "source_ref", "collection_ref", "digest")):
                return CitationFinding(**base, code="manifest_mismatch")
            if not manifest.verified or not manifest.source_active or manifest.expires_at <= self.clock() or manifest.updated_at > self.clock():
                return CitationFinding(**base, code="source_unavailable")
            if sha256(doc.text.encode()).hexdigest() != manifest.digest:
                return CitationFinding(**base, code="integrity_failed")
            private = Check.model_validate(await self.ports.privacy(identity, (claim.text, doc.text)))
            if not private.permitted:
                return CitationFinding(**base, code="privacy_denied")
            if manifest.version != citation.version:
                return CitationFinding(**base, exists=True, version_matches=False, code="version_mismatch")
            match = EvidenceMatch.model_validate(await self.ports.match(claim.text, doc.text))
            if any(s.start >= s.end or s.end > len(doc.text) for s in match.spans):
                return CitationFinding(**base, exists=True, version_matches=True, code="invalid_evidence_span")
            if match.method == "similarity_only" or (match.state in {"SUPPORTED", "PARTIALLY_SUPPORTED", "CONTRADICTORY"} and (not match.spans or match.confidence == 0)):
                return CitationFinding(**base, exists=True, version_matches=True, similarity=match.similarity, code="insufficient_evidence")
            await self._grant(identity, "citations.source.read", citation.document_ref)
            latest = await self.ports.resolve(identity, citation.document_ref)
            if latest is None or CitationSource.model_validate(latest) != source or manifest.expires_at <= self.clock():
                return CitationFinding(**base, code="source_changed")
            return CitationFinding(**base, exists=True, version_matches=True, state=match.state, code="assessed",
                confidence=match.confidence, similarity=match.similarity, method=match.method,
                source_ref=doc.source_ref, provenance_ref=manifest.provenance_ref, digest=manifest.digest, spans=match.spans)
        except asyncio.CancelledError:
            raise
        except Exception:
            # Do not disclose whether a denied reference exists, nor exception text.
            return CitationFinding(**base, code="source_unavailable")

    async def verify(self, request: CitationRequest, credential: str) -> CitationReport:
        request = CitationRequest.model_validate(request)
        claims = extract_claims(request.response)
        async with asyncio.timeout(self.timeout):
            identity = Identity.model_validate(await self.ports.identify(credential))
            if identity.agent_ref != request.agent_ref:
                raise PermissionError("citation_identity_mismatch")
            await self._grant(identity, "citations.verify", request.request_id)
            private = Check.model_validate(await self.ports.privacy(identity, (request.response,)))
            if not private.permitted:
                raise PermissionError("citation_privacy_denied")
        findings = []
        timed_out = False
        try:
            async with asyncio.timeout(self.timeout):
                for claim in claims:
                    citations = tuple([await self._citation(identity, request, claim, c) for c in claim.citations])
                    findings.append(self._claim(claim, citations))
        except TimeoutError:
            timed_out = True
        # Preserve every claim in the denominator; unfinished work is never green.
        for claim in claims[len(findings):]:
            findings.append(ClaimFinding(index=claim.index, start=claim.start, end=claim.end, state="UNVERIFIABLE",
                confidence=0.0, citations=tuple(CitationFinding(citation=c, code="timeout") for c in claim.citations), warnings=("verification_timeout",)))
        count = len(findings)
        citation_count = sum(len(c.citations) for c in findings)
        supported = sum(c.state == "SUPPORTED" for c in findings)
        correct = sum(c.state == "SUPPORTED" for f in findings for c in f.citations)
        states = {f.state for f in findings}
        state = ("CONTRADICTORY" if "CONTRADICTORY" in states else "SUPPORTED" if states == {"SUPPORTED"}
                 else "PARTIALLY_SUPPORTED" if supported or "PARTIALLY_SUPPORTED" in states
                 else "UNVERIFIABLE" if "UNVERIFIABLE" in states else "UNSUPPORTED")
        warnings = tuple(sorted({w for f in findings for w in f.warnings} | ({"verification_timeout"} if timed_out else set())))
        report = CitationReport(assessment_id=uuid4(), request_id=request.request_id, organization_id=identity.organization_id,
            response_sha256=sha256(request.response.encode("utf-8")).hexdigest(),
            assessed_at=self.clock(), state=state, claims=tuple(findings),
            citation_completeness=sum(any(c.citation.valid for c in f.citations) for f in findings)/count,
            citation_correctness=correct/citation_count if citation_count else None,
            grounding=supported/count, evidence_confidence=sum(f.confidence for f in findings)/count,
            missing_evidence_warnings=warnings,
            summary=f"{supported} of {count} claim units supported; {correct} of {citation_count} citation occurrences support their associated claim. State: {state}. Source agreement does not establish factual truth.")
        self._history[(identity.organization_id, report.assessment_id)] = report
        while len(self._history) > self.history_limit:
            self._history.popitem(last=False)
        return report

    @staticmethod
    def _claim(claim, citations):
        warnings = {c.code for c in citations if c.code != "assessed"}
        ids = [(c.citation.document_ref, c.citation.version) for c in citations if c.citation.valid]
        if len(ids) != len(set(ids)):
            warnings.add("duplicate_citation")
        states = {c.state for c in citations}
        if not citations:
            state = "UNSUPPORTED"
            warnings.add("missing_citation")
        elif "CONTRADICTORY" in states:
            state = "CONTRADICTORY"
        elif "SUPPORTED" in states:
            state = "SUPPORTED"
        elif "PARTIALLY_SUPPORTED" in states:
            state = "PARTIALLY_SUPPORTED"
        elif "UNVERIFIABLE" in states:
            state = "UNVERIFIABLE"
        else:
            state = "UNSUPPORTED"
        if state in {"UNSUPPORTED", "PARTIALLY_SUPPORTED"}:
            warnings.add("missing_support")
        if "CONTRADICTORY" in states and "SUPPORTED" in states:
            warnings.add("conflicting_sources")
        confidence = max((c.confidence for c in citations if c.state == state), default=0.0)
        return ClaimFinding(index=claim.index, start=claim.start, end=claim.end, state=state, confidence=confidence,
                            citations=citations, warnings=tuple(sorted(warnings)))

    async def history(self, credential: str, assessment_id: UUID) -> CitationReport | None:
        async with asyncio.timeout(self.timeout):
            identity = Identity.model_validate(await self.ports.identify(credential))
            await self._grant(identity, "citations.history.read", assessment_id)
            report = self._history.get((identity.organization_id, assessment_id))
            if report is not None:
                for claim in report.claims:
                    for citation in claim.citations:
                        if citation.exists:
                            await self._grant(identity, "citations.source.read", citation.citation.document_ref)
            return report


def grounded(generation: Generation, documents: tuple[Document, ...]) -> bool:
    """Conservative extractive grounding; does not certify semantic truth."""
    texts = {d.document_ref: d.text for d in documents}
    return all(c.text.strip() and c.document_ref in texts and c.text in texts[c.document_ref] for c in generation.claims)
