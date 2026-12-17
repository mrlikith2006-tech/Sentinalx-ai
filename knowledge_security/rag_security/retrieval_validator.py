import asyncio
import math
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from typing import Literal
from uuid import UUID, uuid4

from pydantic import AwareDatetime, Field

from backend.contracts.gateway import Authorization, Check, Evidence, Identity
from backend.contracts.security_events import Event, Kind
from ml_engine.training.schema import SecurityCategory

from .contracts import Document, RagRequest


def scoped(identity: Identity, request: RagRequest, documents: tuple[Document, ...]) -> bool:
    return bool(documents) and len(documents) <= request.limit and len({d.document_ref for d in documents}) == len(documents) and all(
        d.organization_id == identity.organization_id and d.collection_ref == request.collection_ref and d.source_ref in request.source_refs for d in documents
    )


def relevance(query: str, text: str) -> float:
    """Lexical overlap heuristic, not calibrated probability."""
    tokens = set(re.findall(r"\w+", query.casefold()))
    return len(tokens & set(re.findall(r"\w+", text.casefold()))) / len(tokens) if tokens else 0.0


class ContextManifest(Evidence):
    organization_id: UUID
    collection_ref: UUID
    source_ref: UUID
    document_ref: UUID
    version: int = Field(ge=1)
    provenance_ref: UUID
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    updated_at: AwareDatetime
    expires_at: AwareDatetime
    verified: bool
    source_active: bool


class SimilarityAssessment(Evidence):
    method: str = Field(min_length=1, max_length=96)
    document_refs: tuple[UUID, ...]
    scores: tuple[float, ...]


class DefensiveFinding(Evidence):
    category: SecurityCategory
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    origin: Literal["model", "mock", "unavailable"]
    evidence_ref: UUID | None = None


class ContextProvenance(Evidence):
    document_ref: UUID
    source_ref: UUID
    provenance_ref: UUID
    version: int
    digest: str
    updated_at: AwareDatetime
    relevance: float


class RetrievalReport(Evidence):
    assessment_id: UUID
    request_id: UUID
    status: str
    assessed_at: AwareDatetime
    similarity_method: str | None = None
    confidence: float = 0.0
    received_count: int = 0
    duplicate_count: int = 0
    omitted_count: int = 0
    context_characters: int = 0
    provenance: tuple[ContextProvenance, ...] = ()
    classification_origin: str | None = None


class ValidatedContext(Evidence):
    report: RetrievalReport
    # Separate from the metadata-only report; never put this object in logs/events.
    documents: tuple[Document, ...] = ()


class RetrievalPolicy(Evidence):
    max_candidates: int = Field(default=32, ge=1, le=128)
    max_candidate_characters: int = Field(default=131072, ge=1, le=262144)
    max_context_characters: int = Field(default=16384, ge=1, le=32768)
    max_age_seconds: int = Field(default=86400, ge=1, le=31536000)
    minimum_similarity: float = Field(default=0.01, ge=0, le=1, allow_inf_nan=False)
    minimum_classifier_confidence: float = Field(default=0.5, gt=0, le=1, allow_inf_nan=False)
    timeout_seconds: float = Field(default=3.0, gt=0, le=30, allow_inf_nan=False)
    allow_mock_classifier: bool = False


@dataclass(frozen=True)
class RetrievalPorts:
    identify: Callable[[str], Awaitable[Identity]]
    authorize: Callable[[Identity, RagRequest, str, tuple[UUID, ...]], Awaitable[Authorization]]
    retrieve: Callable[[Identity, RagRequest], Awaitable[tuple[Document, ...]]]
    manifest: Callable[[Identity, UUID], Awaitable[ContextManifest | None]]
    privacy: Callable[[Identity, RagRequest, tuple[Document, ...]], Awaitable[Check]]
    classify: Callable[[Identity, RagRequest, tuple[Document, ...]], Awaitable[DefensiveFinding]]
    consistency: Callable[[Identity, tuple[Document, ...]], Awaitable[Check]]
    similarity: Callable[[str, tuple[Document, ...]], Awaitable[SimilarityAssessment]]
    publish: Callable[[Event], Awaitable[None]]


async def lexical_similarity(query: str, documents: tuple[Document, ...]) -> SimilarityAssessment:
    return SimilarityAssessment(method="lexical-overlap-v1", document_refs=tuple(d.document_ref for d in documents),
                                scores=tuple(relevance(query, d.text) for d in documents))


class EmbeddingSimilarity:
    """Cosine over an explicitly provisioned encoder; never downloads a model."""
    def __init__(self, encode: Callable[[tuple[str, ...]], Awaitable[tuple[tuple[float, ...], ...]]], model_revision: str):
        if not model_revision or len(model_revision) > 80:
            raise ValueError("invalid_model_revision")
        self.encode, self.model_revision = encode, model_revision

    async def __call__(self, query: str, documents: tuple[Document, ...]) -> SimilarityAssessment:
        vectors = await self.encode((query, *(d.text for d in documents)))
        if len(vectors) != len(documents)+1 or not vectors or not 0 < len(vectors[0]) <= 4096:
            raise ValueError("invalid_embeddings")
        dimension = len(vectors[0])
        normalized = []
        for vector in vectors:
            if len(vector) != dimension or not all(math.isfinite(v) for v in vector):
                raise ValueError("invalid_embeddings")
            norm = math.hypot(*vector)
            if not math.isfinite(norm) or norm == 0:
                raise ValueError("invalid_embeddings")
            normalized.append(tuple(v / norm for v in vector))
        query_vector = normalized[0]
        scores = tuple(max(0.0, min(1.0, sum(a*b for a, b in zip(query_vector, v)))) for v in normalized[1:])
        return SimilarityAssessment(method="cosine:" + self.model_revision,
            document_refs=tuple(d.document_ref for d in documents), scores=scores)


class RetrievalDenied(Exception):
    pass


class RetrievalValidator:
    """Owner-local retrieval orchestration. All external evidence is revalidated."""
    def __init__(self, ports: RetrievalPorts, policy: RetrievalPolicy | None = None,
                 clock: Callable[[], datetime] = lambda: datetime.now(UTC)):
        self.ports, self.policy, self.clock = ports, policy or RetrievalPolicy(), clock

    async def evaluate(self, request: RagRequest, credential: str) -> ValidatedContext:
        request = RagRequest.model_validate(request)
        identity = None
        documents = ()
        provenance = ()
        method = origin = None
        received = duplicates = omitted = 0
        confidence = 0.0
        assessment_id = uuid4()
        now = self.clock()
        status = "unavailable"

        async def authorize(action, refs):
            grant = Authorization.model_validate(await self.ports.authorize(identity, request, action, refs))
            if grant.outcome != "allow":
                raise RetrievalDenied("authorization_" + grant.outcome)

        async def private(items):
            check = Check.model_validate(await self.ports.privacy(identity, request, items))
            if not check.permitted:
                raise RetrievalDenied("privacy_denied")

        try:
            async with asyncio.timeout(self.policy.timeout_seconds):
                identity = Identity.model_validate(await self.ports.identify(credential))
                if identity.agent_ref != request.agent_ref:
                    raise RetrievalDenied("identity_mismatch")
                if not request.query.strip() or len(set(request.source_refs)) != len(request.source_refs):
                    raise RetrievalDenied("invalid_query")
                await authorize("rag.retrieve", request.source_refs)
                await private(())
                candidates = await self.ports.retrieve(identity, request)
                if not isinstance(candidates, tuple) or len(candidates) > self.policy.max_candidates:
                    raise RetrievalDenied("candidate_limit")
                received = len(candidates)
                candidates = tuple(Document.model_validate(d) for d in candidates)
                if not candidates:
                    raise RetrievalDenied("missing_context")
                if sum(len(d.text) for d in candidates) > self.policy.max_candidate_characters:
                    raise RetrievalDenied("candidate_limit")
                manifests = {}
                unique = {}
                hashes = set()
                for doc in candidates:
                    if (doc.organization_id != identity.organization_id or doc.collection_ref != request.collection_ref
                            or doc.source_ref not in request.source_refs):
                        raise RetrievalDenied("scope_denied")
                    # Document permissions must pass before manifest/content enrichment.
                    await authorize("rag.read", (doc.document_ref,))
                    raw = await self.ports.manifest(identity, doc.document_ref)
                    if raw is None:
                        raise RetrievalDenied("unknown_document")
                    manifest = ContextManifest.model_validate(raw)
                    for field in ("organization_id", "collection_ref", "source_ref", "document_ref", "digest"):
                        if getattr(doc, field) != getattr(manifest, field):
                            raise RetrievalDenied("manifest_mismatch")
                    if not manifest.verified or not manifest.source_active:
                        raise RetrievalDenied("document_unverified")
                    if manifest.updated_at > now or manifest.expires_at <= now or (now-manifest.updated_at).total_seconds() > self.policy.max_age_seconds:
                        raise RetrievalDenied("stale_context")
                    if sha256(doc.text.encode()).hexdigest() != manifest.digest:
                        raise RetrievalDenied("integrity_failed")
                    if not doc.text.strip() or any(ord(c) < 32 and c not in "\r\n\t" for c in doc.text):
                        raise RetrievalDenied("invalid_context")
                    if doc.document_ref in unique and (unique[doc.document_ref] != doc or manifests[doc.document_ref] != manifest):
                        raise RetrievalDenied("inconsistent_context")
                    if doc.document_ref in unique or doc.digest in hashes:
                        duplicates += 1
                        continue
                    unique[doc.document_ref] = doc
                    manifests[doc.document_ref] = manifest
                    hashes.add(doc.digest)
                items = tuple(unique.values())
                await private(items)
                consistency = Check.model_validate(await self.ports.consistency(identity, items))
                if not consistency.permitted:
                    raise RetrievalDenied("inconsistent_context")
                finding = DefensiveFinding.model_validate(await self.ports.classify(identity, request, items))
                origin = finding.origin
                if origin == "unavailable" or (origin == "mock" and not self.policy.allow_mock_classifier):
                    raise RetrievalDenied("classifier_unavailable")
                if finding.category != SecurityCategory.BENIGN or finding.confidence < self.policy.minimum_classifier_confidence:
                    raise RetrievalDenied("context_needs_review")
                ranking = SimilarityAssessment.model_validate(await self.ports.similarity(request.query, items))
                method = ranking.method
                if ranking.document_refs != tuple(d.document_ref for d in items) or len(ranking.scores) != len(items):
                    raise RetrievalDenied("invalid_similarity")
                if not all(math.isfinite(s) and 0 <= s <= 1 for s in ranking.scores):
                    raise RetrievalDenied("invalid_similarity")
                selected = []
                traces = []
                length = 0
                for doc, similarity in sorted(zip(items, ranking.scores), key=lambda item: (-item[1], str(item[0].document_ref))):
                    if similarity < self.policy.minimum_similarity or len(selected) >= request.limit or length+len(doc.text) > self.policy.max_context_characters:
                        omitted += 1
                        continue
                    # Keep whole documents so fingerprints/citation spans are preserved.
                    selected.append(doc)
                    length += len(doc.text)
                    manifest = manifests[doc.document_ref]
                    traces.append(ContextProvenance(document_ref=doc.document_ref, source_ref=doc.source_ref,
                        provenance_ref=manifest.provenance_ref, version=manifest.version, digest=doc.digest,
                        updated_at=manifest.updated_at, relevance=similarity))
                if not selected:
                    raise RetrievalDenied("missing_relevant_context")
                documents, provenance = tuple(selected), tuple(traces)
                await private(documents)
                await authorize("rag.context.deliver", tuple(d.document_ref for d in documents))
                for doc in documents:
                    current = await self.ports.manifest(identity, doc.document_ref)
                    if current is None or ContextManifest.model_validate(current) != manifests[doc.document_ref]:
                        raise RetrievalDenied("context_changed")
                    final_now = self.clock()
                    if (final_now >= manifests[doc.document_ref].expires_at
                            or (final_now-manifests[doc.document_ref].updated_at).total_seconds() > self.policy.max_age_seconds):
                        raise RetrievalDenied("stale_context")
                confidence = sum(p.relevance for p in provenance) / len(provenance) * finding.confidence
                status = "completed"
        except RetrievalDenied as exc:
            status = str(exc)
        except TimeoutError:
            status = "timeout"
        except asyncio.CancelledError:
            raise
        except Exception:
            status = "unavailable"
        if identity is not None:
            try:
                async with asyncio.timeout(self.policy.timeout_seconds):
                    await self.ports.publish(Event(organization_id=identity.organization_id, correlation_id=request.request_id,
                        subject_ref=assessment_id, occurred_at=self.clock(), producer="rag",
                        kind=Kind.SECURITY_ASSESSED if status == "completed" else Kind.SECURITY_BLOCKED))
            except asyncio.CancelledError:
                raise
            except Exception:
                status = "event_unavailable"
        if status != "completed":
            documents, provenance, confidence = (), (), 0.0
        return ValidatedContext(report=RetrievalReport(assessment_id=assessment_id, request_id=request.request_id,
            status=status, assessed_at=now, similarity_method=method, confidence=confidence,
            received_count=received, duplicate_count=duplicates, omitted_count=omitted,
            context_characters=sum(len(d.text) for d in documents), provenance=provenance,
            classification_origin=origin), documents=documents)
