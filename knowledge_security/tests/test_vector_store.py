import asyncio
import tempfile
from hashlib import sha256
from uuid import UUID, uuid4

import pytest

from backend.contracts.gateway import Check, Identity
from knowledge_security.vector_store.access_manager import VectorAccessManager
from knowledge_security.vector_store.qdrant_client import (
    EmbeddingResult,
    LocalVectorStore,
    StoreConfig,
)

ORG, ORG2, AGENT = UUID(int=1), UUID(int=9), UUID(int=2)
DIM = 8


def fake_embed(text: str):
    h = sha256(text.encode()).digest()
    vec = [((h[i % len(h)] / 255.0) * 2 - 1) for i in range(DIM)]
    return EmbeddingResult(vector=tuple(vec), embedding_version="emb-v1",
                           model_id="fake-embed", dim=DIM)


def make_store(tmpdir, *, allow_actions=None, events=None):
    captured = events if events is not None else []

    async def authorize(identity, action, ref):
        if allow_actions is not None:
            return Check(permitted=action in allow_actions)
        return Check(permitted=True)

    async def publish(event):
        captured.append(event)

    cfg = StoreConfig(url=None, local_path=str(tmpdir), vector_size=DIM,
                      timeout_seconds=10)
    return LocalVectorStore(cfg, embed=fake_embed, authorize=authorize,
                             publish=publish), captured


def ident(org=ORG, agent=AGENT):
    return Identity(organization_id=org, agent_ref=agent)


def test_payload_validation_rejects_raw_content():
    mgr = VectorAccessManager(authorize=None)
    ok, _ = mgr.validate_payload({"org_id": str(ORG), "doc_ref": str(uuid4()),
                                  "doc_version": 1, "embedding_version": "e1",
                                  "text_sha256": "a" * 64, "classification": "INTERNAL",
                                  "purposes": ["audit"], "indexed_at": "t"}, ORG)
    assert ok
    bad, reason = mgr.validate_payload({"org_id": str(ORG), "doc_ref": str(uuid4()),
                                        "doc_version": 1, "embedding_version": "e1",
                                        "text_sha256": "a" * 64, "classification": "INTERNAL",
                                        "purposes": ["audit"], "indexed_at": "t",
                                        "text": "raw secret"}, ORG)
    assert not bad and reason == "forbidden_payload_keys"
    bad2, r2 = mgr.validate_payload({"org_id": str(ORG2), "doc_ref": str(uuid4()),
                                     "doc_version": 1, "embedding_version": "e1",
                                     "text_sha256": "a" * 64, "classification": "INTERNAL",
                                     "purposes": ["audit"], "indexed_at": "t"}, ORG)
    assert not bad2 and r2 == "org_mismatch"


def test_index_and_search_same_org():
    with tempfile.TemporaryDirectory() as td:
        store, events = make_store(td)
        asyncio.run(store.index(ident(), doc_ref=uuid4(), doc_version=1,
                                text="quarterly revenue grew strongly", classification="INTERNAL",
                                purposes=("audit",), content_ref="doc-1"))
        hits = asyncio.run(store.search(ident(), text="revenue growth", purpose="audit",
                                        max_classification="INTERNAL"))
        assert len(hits) == 1
        assert hits[0].doc_version == 1
        assert events and events[-1]["event"] == "rag.search"


def test_org_isolation_no_cross_retrieval():
    with tempfile.TemporaryDirectory() as td:
        store, _ = make_store(td)
        doc = uuid4()
        asyncio.run(store.index(ident(ORG), doc_ref=doc, doc_version=1,
                                text="org one secret fixture", classification="RESTRICTED",
                                purposes=("audit",)))
        # ORG2 searches same text: different collection, no hits.
        hits2 = asyncio.run(store.search(ident(ORG2), text="org one secret fixture",
                                         purpose="audit"))
        assert hits2 == []


def test_metadata_filter_purpose_and_classification():
    with tempfile.TemporaryDirectory() as td:
        store, _ = make_store(td)
        asyncio.run(store.index(ident(), doc_ref=uuid4(), doc_version=1,
                                text="alpha fixture", classification="PUBLIC",
                                purposes=("audit",)))
        asyncio.run(store.index(ident(), doc_ref=uuid4(), doc_version=1,
                                text="beta fixture", classification="CONFIDENTIAL",
                                purposes=("export",)))
        hits = asyncio.run(store.search(ident(), text="fixture", purpose="audit",
                                        max_classification="INTERNAL"))
        assert len(hits) == 1
        assert hits[0].classification == "PUBLIC"


def test_independent_authorization_blocks_denied_docs():
    with tempfile.TemporaryDirectory() as td:
        # authorize denies rag.documents.read but allows rag.index
        store, _ = make_store(td, allow_actions={"rag.index", "rag.delete"})
        asyncio.run(store.index(ident(), doc_ref=uuid4(), doc_version=1,
                                text="gamma fixture", classification="INTERNAL",
                                purposes=("audit",)))
        hits = asyncio.run(store.search(ident(), text="gamma fixture",
                                        purpose="audit"))
        assert hits == []  # retrieved but independently denied
        m = store.metrics()
        assert m.denied_retrievals >= 1


def test_index_denied_without_permission():
    with tempfile.TemporaryDirectory() as td:
        store, _ = make_store(td, allow_actions=set())
        with pytest.raises(PermissionError):
            asyncio.run(store.index(ident(), doc_ref=uuid4(), doc_version=1,
                                    text="x", classification="PUBLIC", purposes=("audit",)))


def test_update_document_versions():
    with tempfile.TemporaryDirectory() as td:
        store, _ = make_store(td)
        doc = uuid4()
        asyncio.run(store.index(ident(), doc_ref=doc, doc_version=1,
                                text="version one text", classification="INTERNAL",
                                purposes=("audit",)))
        asyncio.run(store.update_document(ident(), doc_ref=doc, new_version=2,
                                          text="version two text", classification="INTERNAL",
                                          purposes=("audit",)))
        hits = asyncio.run(store.search(ident(), text="version", purpose="audit"))
        assert len(hits) == 1 and hits[0].doc_version == 2


def test_delete_document_verified():
    with tempfile.TemporaryDirectory() as td:
        store, _ = make_store(td)
        doc = uuid4()
        asyncio.run(store.index(ident(), doc_ref=doc, doc_version=1,
                                text="deletable fixture", classification="INTERNAL",
                                purposes=("audit",)))
        remaining = asyncio.run(store.delete_document(ident(), doc))
        assert remaining == 0
        hits = asyncio.run(store.search(ident(), text="deletable", purpose="audit"))
        assert hits == []


def test_consistency_and_health():
    with tempfile.TemporaryDirectory() as td:
        store, _ = make_store(td)
        asyncio.run(store.index(ident(), doc_ref=uuid4(), doc_version=1,
                                text="consistency fixture", classification="INTERNAL",
                                purposes=("audit",)))
        rep = asyncio.run(store.verify_consistency(ident()))
        assert rep["consistent"] and rep["points"] >= 1
        h = store.health()
        assert h["status"] == "healthy" and h["collections"] >= 1
        snap = asyncio.run(store.create_snapshot(ident()))
        assert snap["status"] == "unsupported"  # local mode honesty


def test_embedding_dim_mismatch_rejected():
    with tempfile.TemporaryDirectory() as td:
        async def bad_embed(text):
            return EmbeddingResult(vector=tuple([0.1] * 16), embedding_version="e",
                                   model_id="bad", dim=16)
        async def authorize(i, a, r):
            return Check(permitted=True)
        store = LocalVectorStore(StoreConfig(local_path=str(td), vector_size=DIM),
                                  embed=bad_embed, authorize=authorize)
        with pytest.raises(ValueError):
            asyncio.run(store.index(ident(), doc_ref=uuid4(), doc_version=1,
                                    text="x", classification="PUBLIC", purposes=("a",)))


def test_metrics_reported():
    with tempfile.TemporaryDirectory() as td:
        store, _ = make_store(td)
        asyncio.run(store.index(ident(), doc_ref=uuid4(), doc_version=1,
                                text="metrics fixture", classification="INTERNAL",
                                purposes=("audit",)))
        asyncio.run(store.search(ident(), text="metrics", purpose="audit"))
        m = store.metrics()
        assert m.operations > 0 and m.points_indexed == 1 and m.searches == 1
