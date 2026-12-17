"""Fail-closed RAG orchestration. No deployed service wiring or policy internals."""
import asyncio
from datetime import UTC, datetime
from uuid import uuid4

from backend.contracts.gateway import Authorization, Check, Identity, SecurityEvent

from .citation_verifier import grounded
from .contracts import Document, Generation, RagRequest, RagResult, Services
from .document_validator import valid_context
from .integrity_checker import intact
from .retrieval_validator import relevance, scoped
from .source_trust import SourceRegistry


class Rejected(Exception):
    pass


class RagGateway:
    def __init__(self, services: Services, registry: SourceRegistry, *, timeout: float = 3.0) -> None:
        if not 0 < timeout <= 30:
            raise ValueError("invalid_timeout")
        self.services, self.registry, self.timeout = services, registry, timeout

    async def evaluate(self, request: RagRequest, credential: str) -> RagResult:
        request = RagRequest.model_validate(request)
        decision_id = uuid4()
        stages: list[str] = []
        identity = None
        policy = None
        output = None
        citations = ()
        confidence = 0.0
        status = "unavailable"

        async def authorize(action, refs):
            nonlocal policy
            result = Authorization.model_validate(await self.services.authorize(identity, request, action, refs))
            policy = result.policy_version
            if result.outcome != "allow":
                raise Rejected("authorization_" + result.outcome)

        async def privacy(documents, generation=None):
            result = Check.model_validate(await self.services.privacy(identity, request, documents, generation))
            if not result.permitted:
                raise Rejected("privacy_denied")

        try:
            async with asyncio.timeout(self.timeout):
                identity = Identity.model_validate(await self.services.identify(credential))
                stages.append("identity_verified")
                if identity.agent_ref != request.agent_ref:
                    raise Rejected("identity_mismatch")
                await authorize("rag.retrieve", request.source_refs)
                stages.append("retrieval_authorized")
                if not request.query.strip() or len(set(request.source_refs)) != len(request.source_refs):
                    raise Rejected("invalid_query")
                stages.append("query_validated")
                await privacy(())
                docs = await self.services.retrieve(identity, request)
                if not isinstance(docs, tuple) or len(docs) > request.limit:
                    raise Rejected("invalid_retrieval")
                docs = tuple(Document.model_validate(d) for d in docs)
                if not scoped(identity, request, docs):
                    raise Rejected("scope_denied")
                await authorize("rag.read", tuple(d.document_ref for d in docs))
                stages.append("retrieval_validated")
                for doc in docs:
                    if not intact(doc, self.registry.digest(doc)):
                        raise Rejected("integrity_failed")
                    source = self.registry.source(doc)
                    if source is None or not source.approved:
                        raise Rejected("source_untrusted")
                stages.extend(("integrity_verified", "source_verified"))
                await privacy(docs)
                stages.append("privacy_verified")
                if not valid_context(docs):
                    raise Rejected("invalid_context")
                scores = [relevance(request.query, d.text) for d in docs]
                if not any(scores):
                    raise Rejected("insufficient_context")
                confidence = sum(scores) / len(scores)
                stages.append("context_validated")
                await authorize("rag.generate", tuple(d.document_ref for d in docs))
                generation = Generation.model_validate(await self.services.generate(identity, request, docs))
                stages.append("generated")
                if not grounded(generation, docs):
                    raise Rejected("grounding_failed")
                await privacy(docs, generation)
                await authorize("rag.release", tuple(d.document_ref for d in docs))
                stages.append("output_validated")
                output = "\n".join(c.text for c in generation.claims)
                citations = tuple(c.document_ref for c in generation.claims)
                status = "completed"
        except Rejected as exc:
            status = str(exc)
        except TimeoutError:
            status = "timeout"
        except asyncio.CancelledError:
            raise
        except Exception:
            status = "unavailable"
        event = SecurityEvent(request_id=request.request_id, decision_id=decision_id, identity=identity,
                              occurred_at=datetime.now(UTC), stages=tuple(stages), result=status, policy_version=policy)
        try:
            async with asyncio.timeout(self.timeout):
                await self.services.publish(event)
        except asyncio.CancelledError:
            raise
        except Exception:
            status = "event_unavailable"
        return RagResult(request_id=request.request_id, decision_id=decision_id, status=status,
                         output=output if status == "completed" else None,
                         citations=citations if status == "completed" else (),
                         confidence=confidence if status == "completed" else 0.0)
