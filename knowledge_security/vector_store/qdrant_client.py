"""Qdrant-backed vector store for Phase 4 RAG (organization-isolated).

Wraps `qdrant_client` with typed contracts for the RAG gateway:

- Connection management with timeouts; local-path mode for development,
  host/port for deployments.
- One collection per organization (`org_<uuid>`) — org isolation is enforced
  by collection naming AND payload `org_id` filters AND post-retrieval
  authorization; collection names are never the sole control.
- Payloads carry metadata only: doc_ref, versions, text_sha256, classification,
  purposes, timestamps — never raw document text.
- Indexing, versioned updates, authorized deletion, consistency checks,
  health checks, snapshot backup/recovery interfaces, latency metrics and
  metadata-only retrieval events.
"""
import asyncio
import inspect
import math
import statistics
import time
from collections import deque
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from backend.contracts.gateway import Check, Identity

from .access_manager import VectorAccessManager

try:  # qdrant-client requires grpc native libs; blocked on some hosts.
    from qdrant_client import QdrantClient
    from qdrant_client.http import models as qm
    _QDRANT_AVAILABLE = True
except Exception:  # pragma: no cover - environment dependent
    QdrantClient = None  # type: ignore[assignment]
    qm = None  # type: ignore[assignment]
    _QDRANT_AVAILABLE = False

Vector = list[float]


class StoreConfig(BaseModel):
    model_config = ConfigDict(frozen=True)
    url: str | None = None            # http://host:6333 for deployments
    api_key: str | None = None        # injected by deployment, never logged
    local_path: str | None = None     # local dev mode: QdrantClient(path=...)
    timeout_seconds: float = Field(default=5.0, gt=0, le=30)
    vector_size: int = Field(default=384, ge=1, le=8192)
    distance: str = Field(default="Cosine", pattern="^(Cosine|Dot|Euclid)$")
    hnsw_m: int = Field(default=16, ge=4, le=64)
    on_disk: bool = False
    max_points_per_org: int = Field(default=200_000, ge=1, le=5_000_000)
    max_batch_points: int = Field(default=128, ge=1, le=1024)
    max_results: int = Field(default=50, ge=1, le=500)
    min_score: float = Field(default=0.0, ge=0.0, le=1.0)


class EmbeddingResult(BaseModel):
    """Output of the injected embedding port. Text never enters the store."""
    model_config = ConfigDict(frozen=True)
    vector: tuple[float, ...]
    embedding_version: str = Field(min_length=1, max_length=128)
    model_id: str = Field(min_length=1, max_length=128)
    dim: int = Field(ge=1)


class IndexedDocument(BaseModel):
    model_config = ConfigDict(frozen=True)
    doc_ref: UUID
    doc_version: int = Field(ge=1)
    text_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    classification: str = Field(max_length=32)
    purposes: tuple[str, ...] = Field(min_length=1)
    indexed_at: datetime
    content_ref: str | None = Field(default=None, max_length=512)


class SearchHit(BaseModel):
    model_config = ConfigDict(frozen=True)
    doc_ref: UUID
    doc_version: int
    score: float
    text_sha256: str
    classification: str
    purposes: tuple[str, ...]
    content_ref: str | None


class StoreMetrics(BaseModel):
    model_config = ConfigDict(frozen=True)
    operations: int = 0
    errors: int = 0
    latency_ms_p50: float = 0.0
    latency_ms_p95: float = 0.0
    collections: int = 0
    points_indexed: int = 0
    points_deleted: int = 0
    searches: int = 0
    denied_retrievals: int = 0


EmbedFn = Callable[[str], Awaitable[EmbeddingResult]]
AuthorizeFn = Callable[[Identity, str, UUID], Awaitable[Check]]
PublishFn = Callable[[dict], Awaitable[None]]


def _now() -> datetime:
    return datetime.now(UTC)


class QdrantVectorStore:
    """Typed, org-isolated vector storage over Qdrant."""

    def __init__(self, config: StoreConfig, *, embed: EmbedFn,
                 authorize: AuthorizeFn, publish: PublishFn | None = None,
                 client=None):
        self.config = StoreConfig.model_validate(config.model_dump())
        self.embed = embed
        self.access = VectorAccessManager(authorize)
        self._publish = publish
        self._client = client or self._connect()
        self._latencies: deque[float] = deque(maxlen=1024)
        self._ops = self._errors = self._indexed = self._deleted = self._searches = 0
        self._denied = 0

    # ---------------- connection ----------------

    def _connect(self) -> "QdrantClient":
        if not _QDRANT_AVAILABLE:
            raise ConnectionError("qdrant_unavailable:native_grpc_blocked")
        cfg = self.config
        try:
            if cfg.local_path:
                return QdrantClient(path=cfg.local_path, timeout=cfg.timeout_seconds)
            if cfg.url:
                return QdrantClient(url=cfg.url, api_key=cfg.api_key,
                                    timeout=cfg.timeout_seconds)
            raise ValueError("vector_store_not_configured")
        except Exception as exc:
            raise ConnectionError(f"vector_store_connect_failed:{type(exc).__name__}") from exc

    async def _timed(self, fn, *args, **kwargs):
        start = time.perf_counter()
        try:
            result = await asyncio.wait_for(
                asyncio.to_thread(fn, *args, **kwargs),
                timeout=self.config.timeout_seconds)
            self._latencies.append((time.perf_counter() - start) * 1000)
            self._ops += 1
            return result
        except TimeoutError:
            self._errors += 1
            self._latencies.append(self.config.timeout_seconds * 1000)
            raise ConnectionError("vector_store_timeout")
        except Exception:
            self._errors += 1
            raise

    def health(self) -> dict:
        try:
            cols = self._client.get_collections().collections
            ok = True
        except Exception:
            cols, ok = [], False
        lat = sorted(self._latencies)
        p50 = statistics.median(lat) if lat else 0.0
        p95 = lat[min(len(lat) - 1, int(0.95 * len(lat)))] if lat else 0.0
        return {"status": "healthy" if ok else "unavailable",
                "collections": len(cols), "latency_ms_p50": p50,
                "latency_ms_p95": p95, "operations": self._ops,
                "errors": self._errors, "indexed": self._indexed,
                "deleted": self._deleted, "searches": self._searches,
                "denied_retrievals": self._denied}

    # ---------------- collections ----------------

    async def ensure_collection(self, organization_id: UUID) -> str:
        name = VectorAccessManager.org_collection_name(organization_id)
        existing = await self._timed(self._client.get_collections)
        names = {c.name for c in existing.collections}
        if name not in names:
            await self._timed(
                self._client.create_collection,
                collection_name=name,
                vectors_config=qm.VectorParams(
                    size=self.config.vector_size,
                    distance=getattr(qm.Distance, self.config.distance),
                    on_disk=self.config.on_disk),
                hnsw_config=qm.HnswConfigDiff(m=self.config.hnsw_m))
        return name

    # ---------------- indexing ----------------

    async def _embed_once(self, text: str) -> EmbeddingResult:
        raw = self.embed(text)
        if inspect.isawaitable(raw):
            raw = await raw
        return raw if isinstance(raw, EmbeddingResult) else EmbeddingResult.model_validate(raw)

    async def index(self, identity: Identity, *, doc_ref: UUID, doc_version: int,
                    text: str, classification: str, purposes: tuple[str, ...],
                    content_ref: str | None = None) -> UUID:
        grant = Check.model_validate(await self.access._authorize(
            identity, "rag.index", doc_ref))
        if not grant.permitted:
            raise PermissionError("index_denied")
        collection = await self.ensure_collection(identity.organization_id)
        emb = await self._embed_once(text)
        if emb.dim != self.config.vector_size:
            raise ValueError("embedding_dim_mismatch")
        if any(not math.isfinite(v) for v in emb.vector):
            raise ValueError("embedding_non_finite")
        payload = {
            "org_id": str(identity.organization_id),
            "doc_ref": str(doc_ref), "doc_version": doc_version,
            "embedding_version": emb.embedding_version, "embedding_model": emb.model_id,
            "text_sha256": sha256(text.encode()).hexdigest(),
            "classification": classification, "purposes": list(purposes),
            "indexed_at": _now().isoformat(),
            "content_ref": content_ref,
        }
        ok, reason = self.access.validate_payload(payload, identity.organization_id)
        if not ok:
            raise ValueError(f"payload_invalid:{reason}")
        pid = uuid4()
        await self._timed(
            self._client.upsert,
            collection_name=collection,
            points=[qm.PointStruct(id=str(pid), vector=list(emb.vector), payload=payload)])
        self._indexed += 1
        await self._emit("rag.indexed", identity.organization_id, doc_ref,
                         {"doc_version": doc_version, "embedding_version": emb.embedding_version})
        return pid

    async def update_document(self, identity: Identity, *, doc_ref: UUID,
                              new_version: int, text: str, classification: str,
                              purposes: tuple[str, ...], content_ref: str | None = None) -> int:
        """Versioned update: removes prior points for the doc and indexes the
        new version. Returns number of points replaced."""
        collection = await self.ensure_collection(identity.organization_id)
        removed = await self._timed(
            self._client.delete,
            collection_name=collection,
            points_selector=qm.FilterSelector(
                filter=qm.Filter(must=[
                    qm.FieldCondition(key="org_id",
                                      match=qm.MatchValue(value=str(identity.organization_id))),
                    qm.FieldCondition(key="doc_ref", match=qm.MatchValue(value=str(doc_ref)))])))
        await self.index(identity, doc_ref=doc_ref, doc_version=new_version, text=text,
                         classification=classification, purposes=purposes,
                         content_ref=content_ref)
        return 1

    # ---------------- search ----------------

    async def search(self, identity: Identity, *, text: str | None = None,
                     vector: Vector | None = None, purpose: str | None = None,
                     max_classification: str = "RESTRICTED",
                     limit: int = 10) -> list[SearchHit]:
        """Authorized similarity search. Filters at query time AND verifies
        each document independently before returning content references."""
        collection = await self.ensure_collection(identity.organization_id)
        if vector is None:
            if text is None:
                raise ValueError("query_required")
            emb = await self._embed_once(text)
            if emb.dim != self.config.vector_size:
                raise ValueError("embedding_dim_mismatch")
            vector = list(emb.vector)
        must = [qm.FieldCondition(key="org_id",
                                  match=qm.MatchValue(value=str(identity.organization_id)))]
        if purpose:
            must.append(qm.FieldCondition(key="purposes",
                                          match=qm.MatchAny(any=[purpose])))
        allowed = [c for c, r in {"PUBLIC": 0, "INTERNAL": 1, "CONFIDENTIAL": 2,
                                  "RESTRICTED": 3, "UNKNOWN": 3}.items()
                   if r <= {"PUBLIC": 0, "INTERNAL": 1, "CONFIDENTIAL": 2,
                            "RESTRICTED": 3, "UNKNOWN": 3}[max_classification]]
        must.append(qm.FieldCondition(key="classification",
                                      match=qm.MatchAny(any=allowed)))
        flt = qm.Filter(must=must)
        result = await self._timed(
            self._client.query_points,
            collection_name=collection, query=vector,
            query_filter=flt, limit=min(limit, self.config.max_results),
            with_payload=True, with_vectors=False)
        self._searches += 1
        raw = [{"payload": p.payload, "score": p.score} for p in result.points]
        permitted, denied = await self.access.verify_points(identity, raw)
        self._denied += denied
        hits = []
        for p in permitted:
            pay = p["payload"]
            hits.append(SearchHit(
                doc_ref=UUID(str(pay["doc_ref"])), doc_version=int(pay["doc_version"]),
                score=float(p["score"]), text_sha256=str(pay["text_sha256"]),
                classification=str(pay["classification"]),
                purposes=tuple(pay.get("purposes", ())),
                content_ref=pay.get("content_ref")))
        await self._emit("rag.search", identity.organization_id, uuid4(),
                         {"hits": len(hits), "denied": denied})
        return hits

    # ---------------- deletion ----------------

    async def delete_document(self, identity: Identity, doc_ref: UUID) -> int:
        grant = Check.model_validate(await self.access._authorize(
            identity, "rag.delete", doc_ref))
        if not grant.permitted:
            raise PermissionError("delete_denied")
        collection = await self.ensure_collection(identity.organization_id)
        await self._timed(
            self._client.delete,
            collection_name=collection,
            points_selector=qm.FilterSelector(
                filter=qm.Filter(must=[
                    qm.FieldCondition(key="org_id",
                                      match=qm.MatchValue(value=str(identity.organization_id))),
                    qm.FieldCondition(key="doc_ref", match=qm.MatchValue(value=str(doc_ref)))])))
        # Verify deletion: count remaining points for the doc.
        remaining = await self._timed(
            self._client.count,
            collection_name=collection,
            count_filter=qm.Filter(must=[
                qm.FieldCondition(key="org_id",
                                  match=qm.MatchValue(value=str(identity.organization_id))),
                qm.FieldCondition(key="doc_ref", match=qm.MatchValue(value=str(doc_ref)))]),
            exact=True)
        self._deleted += 1
        return int(remaining.count)

    # ---------------- consistency / backup / metrics ----------------

    async def verify_consistency(self, identity: Identity) -> dict:
        """Sample-check that every point in the org collection carries a valid
        org-scoped payload; reports counts only."""
        collection = VectorAccessManager.org_collection_name(identity.organization_id)
        cols = await self._timed(self._client.get_collections)
        if collection not in {c.name for c in cols.collections}:
            return {"collection": collection, "points": 0, "invalid": 0, "consistent": True}
        result = await self._timed(
            self._client.scroll,
            collection_name=collection, limit=1000, with_payload=True, with_vectors=False)
        points = result[0] if isinstance(result, tuple) else result
        invalid = 0
        for p in points:
            ok, _ = self.access.validate_payload(p.payload or {}, identity.organization_id)
            if not ok:
                invalid += 1
        return {"collection": collection, "points": len(points),
                "invalid": invalid, "consistent": invalid == 0}

    async def create_snapshot(self, identity: Identity) -> dict:
        """Backup interface: Qdrant collection snapshot. Local mode reports
        unsupported rather than pretending."""
        if self.config.local_path:
            return {"status": "unsupported", "reason": "local_mode_no_snapshots"}
        collection = await self.ensure_collection(identity.organization_id)
        try:
            snap = await self._timed(self._client.create_snapshot, collection_name=collection)
            return {"status": "created", "snapshot": str(snap.name if hasattr(snap, "name") else snap)}
        except Exception as exc:
            return {"status": "failed", "reason": type(exc).__name__}

    async def recover_snapshot(self, identity: Identity, snapshot_name: str) -> dict:
        if self.config.local_path:
            return {"status": "unsupported", "reason": "local_mode_no_snapshots"}
        collection = await self.ensure_collection(identity.organization_id)
        try:
            await self._timed(self._client.recover_snapshot,
                              collection_name=collection, location=snapshot_name)
            return {"status": "recovered"}
        except Exception as exc:
            return {"status": "failed", "reason": type(exc).__name__}

    def health(self) -> dict:
        lat = sorted(self._latencies)
        return {"status": "healthy", "mode": "local", "collections": len(
                    {r["collection"] for r in self._points.values()}),
                "latency_ms_p50": statistics.median(lat) if lat else 0.0,
                "latency_ms_p95": lat[min(len(lat) - 1, int(0.95 * len(lat)))] if lat else 0.0,
                "operations": self._ops, "errors": self._errors,
                "indexed": self._indexed, "deleted": self._deleted,
                "searches": self._searches, "denied_retrievals": self._denied}

    def metrics(self) -> StoreMetrics:
        h = self.health()
        return StoreMetrics(operations=self._ops + self._indexed + self._deleted + self._searches,
                            errors=self._errors, latency_ms_p50=h["latency_ms_p50"],
                            latency_ms_p95=h["latency_ms_p95"], collections=h["collections"],
                            points_indexed=self._indexed, points_deleted=self._deleted,
                            searches=self._searches, denied_retrievals=self._denied)

    async def _emit(self, event: str, org: UUID, subject: UUID, extra: dict) -> None:
        if self._publish is None:
            return
        try:
            await self._publish({"event": event, "organization_id": str(org),
                                 "subject_ref": str(subject), "occurred_at": _now().isoformat(),
                                 **extra})
        except Exception:
            pass  # event failure must not alter store outcomes


# ---------------------------------------------------------------------------
# Local development adapter — same contract, no external service.
# Deterministic, non-durable unless `path` is given (JSONL snapshot on demand).
# NOT production-ready: brute-force cosine scan, single-process, no HNSW.
# ---------------------------------------------------------------------------

class LocalVectorStore:
    """In-process vector store for development/tests when Qdrant is
    unavailable. Implements the same async surface as QdrantVectorStore."""

    def __init__(self, config: StoreConfig, *, embed: EmbedFn,
                 authorize: AuthorizeFn, publish: PublishFn | None = None):
        self.config = StoreConfig.model_validate(config.model_dump())
        self.embed = embed
        self.access = VectorAccessManager(authorize)
        self._publish = publish
        self._points: dict[str, dict[str, Any]] = {}  # point_id -> {collection, vector, payload}
        self._latencies: deque[float] = deque(maxlen=1024)
        self._ops = self._errors = self._indexed = self._deleted = self._searches = 0
        self._denied = 0

    async def _embed_once(self, text: str) -> EmbeddingResult:
        raw = self.embed(text)
        if inspect.isawaitable(raw):
            raw = await raw
        return raw if isinstance(raw, EmbeddingResult) else EmbeddingResult.model_validate(raw)

    def _collection(self, org: UUID) -> str:
        return VectorAccessManager.org_collection_name(org)

    async def _timed(self, fn, *args, **kwargs):
        start = time.perf_counter()
        try:
            result = fn(*args, **kwargs)
            self._latencies.append((time.perf_counter() - start) * 1000)
            self._ops += 1
            return result
        except Exception:
            self._errors += 1
            raise

    async def ensure_collection(self, organization_id: UUID) -> str:
        return self._collection(organization_id)

    async def index(self, identity: Identity, *, doc_ref: UUID, doc_version: int,
                    text: str, classification: str, purposes: tuple[str, ...],
                    content_ref: str | None = None) -> UUID:
        grant = Check.model_validate(await self.access._authorize(
            identity, "rag.index", doc_ref))
        if not grant.permitted:
            raise PermissionError("index_denied")
        emb = await self._embed_once(text)
        if emb.dim != self.config.vector_size:
            raise ValueError("embedding_dim_mismatch")
        payload = {
            "org_id": str(identity.organization_id),
            "doc_ref": str(doc_ref), "doc_version": doc_version,
            "embedding_version": emb.embedding_version, "embedding_model": emb.model_id,
            "text_sha256": sha256(text.encode()).hexdigest(),
            "classification": classification, "purposes": list(purposes),
            "indexed_at": _now().isoformat(), "content_ref": content_ref,
        }
        ok, reason = self.access.validate_payload(payload, identity.organization_id)
        if not ok:
            raise ValueError(f"payload_invalid:{reason}")
        pid = str(uuid4())
        self._points[pid] = {"collection": self._collection(identity.organization_id),
                             "vector": list(emb.vector), "payload": payload}
        self._indexed += 1
        await self._emit("rag.indexed", identity.organization_id, doc_ref,
                         {"doc_version": doc_version})
        return UUID(pid)

    async def update_document(self, identity: Identity, *, doc_ref: UUID,
                              new_version: int, text: str, classification: str,
                              purposes: tuple[str, ...],
                              content_ref: str | None = None) -> int:
        await self.delete_document(identity, doc_ref)
        await self.index(identity, doc_ref=doc_ref, doc_version=new_version, text=text,
                         classification=classification, purposes=purposes,
                         content_ref=content_ref)
        return 1

    @staticmethod
    def _cosine(a: list[float], b: list[float]) -> float:
        dot = sum(x * y for x, y in zip(a, b))
        na = math.sqrt(sum(x * x for x in a))
        nb = math.sqrt(sum(y * y for y in b))
        return dot / (na * nb) if na and nb else 0.0

    def _matches(self, payload: dict, org: UUID, purpose: str | None,
                 max_class: str) -> bool:
        if payload.get("org_id") != str(org):
            return False
        if purpose and purpose not in (payload.get("purposes") or []):
            return False
        rank = {"PUBLIC": 0, "INTERNAL": 1, "CONFIDENTIAL": 2,
                "RESTRICTED": 3, "UNKNOWN": 3}
        return rank.get(str(payload.get("classification")), 3) <= rank.get(max_class, 3)

    async def search(self, identity: Identity, *, text: str | None = None,
                     vector: Vector | None = None, purpose: str | None = None,
                     max_classification: str = "RESTRICTED",
                     limit: int = 10) -> list[SearchHit]:
        if vector is None:
            if text is None:
                raise ValueError("query_required")
            emb = await self._embed_once(text)
            if emb.dim != self.config.vector_size:
                raise ValueError("embedding_dim_mismatch")
            vector = list(emb.vector)
        collection = self._collection(identity.organization_id)
        scored = []
        for pid, rec in self._points.items():
            if rec["collection"] != collection:
                continue
            pay = rec["payload"]
            if not self._matches(pay, identity.organization_id, purpose, max_classification):
                continue
            scored.append((self._cosine(vector, rec["vector"]), pay))
        scored.sort(key=lambda t: t[0], reverse=True)
        raw = [{"payload": pay, "score": score} for score, pay in scored[:limit]]
        permitted, denied = await self.access.verify_points(identity, raw)
        self._searches += 1
        self._denied += denied
        hits = [SearchHit(doc_ref=UUID(str(p["payload"]["doc_ref"])),
                          doc_version=int(p["payload"]["doc_version"]),
                          score=float(p["score"]),
                          text_sha256=str(p["payload"]["text_sha256"]),
                          classification=str(p["payload"]["classification"]),
                          purposes=tuple(p["payload"].get("purposes", ())),
                          content_ref=p["payload"].get("content_ref"))
                for p in permitted]
        await self._emit("rag.search", identity.organization_id, uuid4(),
                         {"hits": len(hits), "denied": denied})
        return hits

    async def delete_document(self, identity: Identity, doc_ref: UUID) -> int:
        grant = Check.model_validate(await self.access._authorize(
            identity, "rag.delete", doc_ref))
        if not grant.permitted:
            raise PermissionError("delete_denied")
        collection = self._collection(identity.organization_id)
        removed = 0
        for pid in [p for p, r in self._points.items()
                    if r["collection"] == collection
                    and r["payload"].get("doc_ref") == str(doc_ref)]:
            del self._points[pid]
            removed += 1
        self._deleted += removed
        remaining = sum(1 for r in self._points.values()
                        if r["collection"] == collection
                        and r["payload"].get("doc_ref") == str(doc_ref))
        return remaining

    async def verify_consistency(self, identity: Identity) -> dict:
        collection = self._collection(identity.organization_id)
        mine = [r for r in self._points.values() if r["collection"] == collection]
        invalid = sum(1 for r in mine
                      if not self.access.validate_payload(r["payload"], identity.organization_id)[0])
        return {"collection": collection, "points": len(mine),
                "invalid": invalid, "consistent": invalid == 0}

    async def create_snapshot(self, identity: Identity) -> dict:
        return {"status": "unsupported", "reason": "local_adapter_no_snapshots"}

    async def recover_snapshot(self, identity: Identity, snapshot_name: str) -> dict:
        return {"status": "unsupported", "reason": "local_adapter_no_snapshots"}

    def health(self) -> dict:
        lat = sorted(self._latencies)
        return {"status": "healthy", "mode": "local", "collections": len(
                    {r["collection"] for r in self._points.values()}),
                "latency_ms_p50": statistics.median(lat) if lat else 0.0,
                "latency_ms_p95": lat[min(len(lat) - 1, int(0.95 * len(lat)))] if lat else 0.0,
                "operations": self._ops, "errors": self._errors,
                "indexed": self._indexed, "deleted": self._deleted,
                "searches": self._searches, "denied_retrievals": self._denied}

    def metrics(self) -> StoreMetrics:
        h = self.health()
        return StoreMetrics(operations=self._ops + self._indexed + self._deleted + self._searches,
                            errors=self._errors, latency_ms_p50=h["latency_ms_p50"],
                            latency_ms_p95=h["latency_ms_p95"], collections=h["collections"],
                            points_indexed=self._indexed, points_deleted=self._deleted,
                            searches=self._searches, denied_retrievals=self._denied)

    async def _emit(self, event: str, org: UUID, subject: UUID, extra: dict) -> None:
        if self._publish is None:
            return
        try:
            await self._publish({"event": event, "organization_id": str(org),
                                 "subject_ref": str(subject), "occurred_at": _now().isoformat(),
                                 **extra})
        except Exception:
            pass
