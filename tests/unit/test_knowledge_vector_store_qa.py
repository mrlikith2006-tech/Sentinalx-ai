"""Phase 4 knowledge-security QA: vector store access manager payload
validation, org isolation, purpose/classification filtering, and
independent post-retrieval authorization on LocalVectorStore.

Uses the approved in-process LocalVectorStore with a deterministic
fake embedder — no Qdrant server, no network, no real embeddings.
"""
from __future__ import annotations

import asyncio
from hashlib import sha256
from uuid import uuid4

import pytest

from backend.contracts.gateway import Check, Identity
from knowledge_security.vector_store.access_manager import (
    FORBIDDEN_PAYLOAD_KEYS,
    REQUIRED_PAYLOAD_KEYS,
    VectorAccessManager,
)
from knowledge_security.vector_store.qdrant_client import (
    EmbeddingResult,
    LocalVectorStore,
    StoreConfig,
)

pytestmark = [pytest.mark.unit]

ORG = uuid4()
OTHER_ORG = uuid4()


def _identity(org=ORG):
    return Identity(organization_id=org, agent_ref=uuid4())


def _embed(text):
    """Deterministic 4-dim fake embedding from text bytes."""
    h = sha256(text.encode()).digest()
    vec = tuple((b - 128) / 128.0 for b in h[:4])
    return EmbeddingResult(vector=vec, embedding_version="fake-v1",
                           model_id="synthetic-hash", dim=4)


async def _embed_async(text):
    return _embed(text)


def _store(authorize=None, publish=None):
    calls = []

    async def default_authorize(identity, action, ref):
        calls.append((action, ref))
        return Check(permitted=True)

    auth = authorize or default_authorize
    return LocalVectorStore(
        StoreConfig(vector_size=4), embed=_embed_async,
        authorize=auth, publish=publish), calls


def _payload(**kw):
    base = {"org_id": str(ORG), "doc_ref": str(uuid4()), "doc_version": 1,
                "embedding_version": "fake-v1", "embedding_model": "m",
                "text_sha256": "a" * 64, "classification": "INTERNAL",
                "purposes": ["qa"], "indexed_at": "2026-12-06T00:00:00+00:00"}
    base.update(kw)
    return base


class TestPayloadValidation:
    def test_valid_payload_accepted(self):
        ok, reason = VectorAccessManager.validate_payload(_payload(), ORG)
        assert ok and reason == "ok"

    @pytest.mark.parametrize("key", sorted(FORBIDDEN_PAYLOAD_KEYS))
    def test_forbidden_keys_rejected(self, key):
        payload = _payload(**{key: "smuggled"})
        ok, reason = VectorAccessManager.validate_payload(payload, ORG)
        assert not ok and reason == "forbidden_payload_keys"

    @pytest.mark.parametrize("missing", REQUIRED_PAYLOAD_KEYS)
    def test_missing_required_keys_rejected(self, missing):
        payload = _payload()
        del payload[missing]
        ok, reason = VectorAccessManager.validate_payload(payload, ORG)
        assert not ok and reason == "missing_payload_keys"

    def test_org_mismatch_rejected(self):
        ok, reason = VectorAccessManager.validate_payload(
            _payload(org_id=str(OTHER_ORG)), ORG)
        assert not ok and reason == "org_mismatch"

    def test_invalid_digest_rejected(self):
        for bad in ("xyz", "A" * 64, "a" * 63, 12345, None):
            ok, _ = VectorAccessManager.validate_payload(
                _payload(text_sha256=bad), ORG)
            assert not ok

    def test_invalid_purposes_rejected(self):
        for bad in ([], "qa", [""], ["x" * 65], [1]):
            ok, _ = VectorAccessManager.validate_payload(
                _payload(purposes=bad), ORG)
            assert not ok

    def test_non_dict_rejected(self):
        ok, reason = VectorAccessManager.validate_payload("nope", ORG)
        assert not ok and reason == "payload_not_object"

    def test_case_insensitive_forbidden_scan(self):
        payload = _payload()
        payload["TeXt"] = "leak"  # mixed case still caught
        ok, _ = VectorAccessManager.validate_payload(payload, ORG)
        assert not ok


class TestFilterConstruction:
    def test_org_filter_is_mandatory(self):
        f = VectorAccessManager.base_filter(ORG)
        assert f["must"][0] == {"key": "org_id",
                                "match": {"value": str(ORG)}}

    def test_purpose_filter(self):
        f = VectorAccessManager.purpose_filter("qa")
        assert f == {"key": "purposes", "match": {"any": ["qa"]}}

    def test_classification_ceiling(self):
        public_only = VectorAccessManager.classification_ceiling("PUBLIC")
        assert public_only["match"]["any"] == ["PUBLIC"]
        internal = VectorAccessManager.classification_ceiling("INTERNAL")
        assert set(internal["match"]["any"]) == {"PUBLIC", "INTERNAL"}
        # UNKNOWN ranks with RESTRICTED ceiling.
        top = VectorAccessManager.classification_ceiling("RESTRICTED")
        assert set(top["match"]["any"]) == {
            "PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED", "UNKNOWN"}

    def test_org_collection_name(self):
        assert VectorAccessManager.org_collection_name(ORG) == f"org_{ORG}"


class TestVerifyPoints:
    def test_denied_documents_dropped_counted(self):
        async def run():
            store, _ = _store()
            good = _payload(doc_ref=str(uuid4()))
            denied_doc = uuid4()
            calls = {"n": 0}

            async def auth(identity, action, ref):
                calls["n"] += 1
                return Check(permitted=ref != denied_doc)
            store.access = VectorAccessManager(auth)
            pts = [{"payload": good},
                   {"payload": _payload(doc_ref=str(denied_doc))}]
            permitted, denied = await store.access.verify_points(
                _identity(), pts)
            assert len(permitted) == 1 and denied == 1
        asyncio.run(run())

    def test_invalid_payload_dropped_without_authz_call(self):
        async def run():
            auth_calls = []

            async def auth(identity, action, ref):
                auth_calls.append(ref)
                return Check(permitted=True)
            store, _ = _store(authorize=auth)
            bad = _payload(text_sha256="bad")
            permitted, denied = await store.access.verify_points(
                _identity(), [{"payload": bad}])
            assert permitted == [] and denied == 1
            assert auth_calls == []  # invalid payloads never reach authz
        asyncio.run(run())

    def test_authorizer_failure_denies_point(self):
        async def run():
            async def auth(identity, action, ref):
                raise ConnectionError("authz down")
            store, _ = _store(authorize=auth)
            permitted, denied = await store.access.verify_points(
                _identity(), [{"payload": _payload()}])
            assert permitted == [] and denied == 1
        asyncio.run(run())


class TestLocalVectorStore:
    def test_index_requires_grant(self):
        async def run():
            async def deny(identity, action, ref):
                return Check(permitted=action != "rag.index")
            store, _ = _store(authorize=deny)
            with pytest.raises(PermissionError):
                await store.index(_identity(), doc_ref=uuid4(),
                                  doc_version=1, text="synthetic",
                                  classification="INTERNAL",
                                  purposes=("qa",))
        asyncio.run(run())

    def test_index_search_roundtrip(self):
        async def run():
            store, _ = _store()
            doc = uuid4()
            await store.index(_identity(), doc_ref=doc, doc_version=1,
                              text="synthetic handbook alpha",
                              classification="INTERNAL", purposes=("qa",))
            hits = await store.search(_identity(), text="alpha",
                                      purpose="qa")
            assert len(hits) == 1
            assert hits[0].doc_ref == doc
            # Payload never contains raw text.
            rec = next(iter(store._points.values()))
            assert "synthetic handbook" not in str(rec["payload"])
            assert rec["payload"]["text_sha256"] == \
                sha256(b"synthetic handbook alpha").hexdigest()
        asyncio.run(run())

    def test_cross_org_isolation(self):
        async def run():
            store, _ = _store()
            await store.index(_identity(ORG), doc_ref=uuid4(),
                              doc_version=1, text="org one doc",
                              classification="INTERNAL", purposes=("qa",))
            hits = await store.search(_identity(OTHER_ORG), text="doc")
            assert hits == []
        asyncio.run(run())

    def test_purpose_filter_enforced(self):
        async def run():
            store, _ = _store()
            await store.index(_identity(), doc_ref=uuid4(), doc_version=1,
                              text="alpha beta", classification="INTERNAL",
                              purposes=("other-purpose",))
            hits = await store.search(_identity(), text="alpha",
                                      purpose="qa")
            assert hits == []
        asyncio.run(run())

    def test_classification_ceiling_enforced(self):
        async def run():
            store, _ = _store()
            await store.index(_identity(), doc_ref=uuid4(), doc_version=1,
                              text="secret alpha", classification="RESTRICTED",
                              purposes=("qa",))
            hits = await store.search(_identity(), text="alpha",
                                      purpose="qa",
                                      max_classification="PUBLIC")
            assert hits == []
            hits = await store.search(_identity(), text="alpha",
                                      purpose="qa",
                                      max_classification="RESTRICTED")
            assert len(hits) == 1
        asyncio.run(run())

    def test_post_retrieval_authz_drops_denied_doc(self):
        async def run():
            denied_doc = uuid4()

            async def auth(identity, action, ref):
                if action == "rag.documents.read" and ref == denied_doc:
                    return Check(permitted=False)
                return Check(permitted=True)
            store, _ = _store(authorize=auth)
            await store.index(_identity(), doc_ref=denied_doc,
                              doc_version=1, text="alpha shared",
                              classification="INTERNAL", purposes=("qa",))
            await store.index(_identity(), doc_ref=uuid4(), doc_version=1,
                              text="alpha shared", classification="INTERNAL",
                              purposes=("qa",))
            hits = await store.search(_identity(), text="alpha",
                                      purpose="qa")
            assert len(hits) == 1
            assert hits[0].doc_ref != denied_doc
            assert store.metrics().denied_retrievals >= 1
        asyncio.run(run())

    def test_delete_requires_grant_and_removes(self):
        async def run():
            denied = {"v": False}

            async def auth(identity, action, ref):
                if action == "rag.delete" and denied["v"]:
                    return Check(permitted=False)
                return Check(permitted=True)
            store, _ = _store(authorize=auth)
            doc = uuid4()
            await store.index(_identity(), doc_ref=doc, doc_version=1,
                              text="alpha", classification="INTERNAL",
                              purposes=("qa",))
            denied["v"] = True
            with pytest.raises(PermissionError):
                await store.delete_document(_identity(), doc)
            hits = await store.search(_identity(), text="alpha")
            assert len(hits) == 1  # still present after denied delete
            denied["v"] = False
            await store.delete_document(_identity(), doc)
            hits = await store.search(_identity(), text="alpha")
            assert hits == []  # revoked doc excluded from retrieval
        asyncio.run(run())

    def test_embedding_dim_mismatch_rejected(self):
        async def run():
            async def wrong_dim(text):
                return EmbeddingResult(vector=(0.1,) * 8,
                                       embedding_version="v", model_id="m",
                                       dim=8)
            async def auth(identity, action, ref):
                return Check(permitted=True)
            store = LocalVectorStore(StoreConfig(vector_size=4),
                                     embed=wrong_dim, authorize=auth)
            with pytest.raises(ValueError):
                await store.index(_identity(), doc_ref=uuid4(),
                                  doc_version=1, text="x",
                                  classification="INTERNAL",
                                  purposes=("qa",))
        asyncio.run(run())

    def test_verify_consistency(self):
        async def run():
            store, _ = _store()
            await store.index(_identity(), doc_ref=uuid4(), doc_version=1,
                              text="alpha", classification="INTERNAL",
                              purposes=("qa",))
            report = await store.verify_consistency(_identity())
            assert report["consistent"] is True and report["points"] == 1
        asyncio.run(run())

    def test_metrics_and_health(self):
        async def run():
            events = []

            async def publish(event):
                events.append(event)
            store, _ = _store(publish=publish)
            await store.index(_identity(), doc_ref=uuid4(), doc_version=1,
                              text="alpha", classification="INTERNAL",
                              purposes=("qa",))
            await store.search(_identity(), text="alpha")
            m = store.metrics()
            assert m.points_indexed == 1 and m.searches == 1
            assert m.operations >= 2
            health = store.health()
            assert isinstance(health, dict)
            assert events  # lifecycle events emitted
        asyncio.run(run())

    def test_search_requires_query_or_vector(self):
        async def run():
            store, _ = _store()
            with pytest.raises(ValueError):
                await store.search(_identity())
        asyncio.run(run())
