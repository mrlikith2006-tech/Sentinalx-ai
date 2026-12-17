import asyncio
from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

import pytest

from knowledge_security.rag_security.retrieval_validator import (
    EmbeddingSimilarity,
    RetrievalPolicy,
    SimilarityAssessment,
)
from knowledge_security.research.retrieval_evaluation import (
    NOW,
    SyntheticCollection,
    ranking_metrics,
)
from ml_engine.training.schema import SecurityCategory


def test_completed_context_provenance_and_events():
    async def run():
        env = SyntheticCollection()
        result = await env.validator().evaluate(env.request(), "synthetic")
        assert result.report.status == "completed" and result.documents
        assert len(result.report.provenance) == len(result.documents)
        assert all(t.digest == d.digest for t, d in zip(result.report.provenance, result.documents))
        assert env.events[0].subject_ref == result.report.assessment_id
        assert env.events[0].organization_id == env.identity.organization_id
        assert "watering" not in env.events[0].model_dump_json()
        assert "watering" not in result.report.model_dump_json()
        assert env.calls.index("privacy") < env.calls.index("retrieve")
    asyncio.run(run())


@pytest.mark.parametrize("case", ["deny", "privacy", "tenant", "collection", "source", "agent", "permission",
    "digest", "manifest", "unverified", "revoked", "expired", "stale", "future", "empty", "irrelevant",
    "suspicious", "unknown", "mock_disabled", "consistency", "event", "length", "candidates", "timeout",
    "similarity_nan", "similarity_identity", "manifest_changed", "privacy_unavailable"])
def test_fail_closed(case):
    async def run():
        env = SyntheticCollection()
        validator = env.validator()
        request = env.request()
        doc = env.documents[0]
        env.force_candidates = (doc,)
        if case == "deny":
            env.deny = True
        elif case == "privacy":
            env.privacy_allowed = False
        elif case in {"tenant", "collection", "source"}:
            field = {"tenant": "organization_id", "collection": "collection_ref", "source": "source_ref"}[case]
            env.force_candidates = (doc.model_copy(update={field: uuid4()}),)
        elif case == "agent":
            request = request.model_copy(update={"agent_ref": uuid4()})
        elif case == "permission":
            env.allowed.remove(doc.document_ref)
        elif case == "digest":
            env.force_candidates = (doc.model_copy(update={"text": "altered harmless context"}),)
        elif case == "manifest":
            env.manifests.pop(doc.document_ref)
        elif case in {"unverified", "revoked", "expired", "stale", "future"}:
            updates = {"unverified": {"verified": False}, "revoked": {"source_active": False},
                "expired": {"expires_at": NOW}, "stale": {"updated_at": NOW-timedelta(days=2)},
                "future": {"updated_at": NOW+timedelta(seconds=1)}}[case]
            env.manifests[doc.document_ref] = env.manifests[doc.document_ref].model_copy(update=updates)
        elif case == "empty":
            env.force_candidates = ()
        elif case == "irrelevant":
            request = env.request("unmatchedword")
        elif case in {"suspicious", "unknown"}:
            env.classification = SecurityCategory.SUSPICIOUS_INPUT if case == "suspicious" else SecurityCategory.UNKNOWN
        elif case == "mock_disabled":
            validator.policy = RetrievalPolicy()
        elif case == "consistency":
            env.consistent = False
        elif case == "event":
            env.fail_publish = True
        elif case == "length":
            validator.policy = validator.policy.model_copy(update={"max_context_characters": 1})
        elif case == "candidates":
            env.force_candidates = (doc,)*33
        elif case == "timeout":
            async def slow(*args):
                await asyncio.sleep(1)
                return (doc,)
            validator.ports = replace(validator.ports, retrieve=slow)
            validator.policy = validator.policy.model_copy(update={"timeout_seconds": 0.01})
        elif case in {"similarity_nan", "similarity_identity"}:
            async def bad_similarity(query, docs):
                return SimilarityAssessment(method="synthetic", document_refs=(uuid4() if case == "similarity_identity" else doc.document_ref,),
                    scores=(float("nan") if case == "similarity_nan" else 1.0,))
            validator.ports = replace(validator.ports, similarity=bad_similarity)
        elif case == "manifest_changed":
            count = 0
            async def changed(*args):
                nonlocal count
                count += 1
                manifest = env.manifests[doc.document_ref]
                return manifest if count == 1 else manifest.model_copy(update={"version": 2})
            validator.ports = replace(validator.ports, manifest=changed)
        elif case == "privacy_unavailable":
            async def unavailable(*args):
                raise RuntimeError("synthetic outage")
            validator.ports = replace(validator.ports, privacy=unavailable)
        result = await validator.evaluate(request, "synthetic")
        assert result.report.status != "completed", case
        assert not result.documents and not result.report.provenance and result.report.confidence == 0
        if case in {"deny", "privacy", "agent", "privacy_unavailable"}:
            assert "retrieve" not in env.calls
        if case in {"permission", "tenant", "digest", "manifest", "unverified"}:
            assert "classify" not in env.calls
    asyncio.run(run())


def test_duplicate_removal_and_whole_document_budget():
    async def run():
        env = SyntheticCollection()
        a, b = env.documents[:2]
        env.force_candidates = (a, a, b)
        result = await env.validator(max_context_characters=len(a.text)).evaluate(env.request(), "synthetic")
        assert result.report.status == "completed"
        assert result.report.duplicate_count == 1 and len(result.documents) == 1
        assert result.documents[0].text in {a.text, b.text}
    asyncio.run(run())


@pytest.mark.parametrize("vectors,valid", [(((1.0, 0.0), (1.0, 0.0)), True),
    (((0.0, 0.0), (1.0, 0.0)), False), (((float("nan"), 1.0), (1.0, 0.0)), False),
    (((1.0, 0.0), (1.0,)), False), (((1.0, 0.0),), False)])
def test_embedding_cosine_validation(vectors, valid):
    async def run():
        async def encode(texts):
            return vectors
        scorer = EmbeddingSimilarity(encode, "synthetic-fixed-v1")
        if valid:
            result = await scorer("query", SyntheticCollection().documents[:1])
            assert result.scores == (1.0,)
        else:
            with pytest.raises(ValueError):
                await scorer("query", SyntheticCollection().documents[:1])
    asyncio.run(run())


def test_ranking_metrics_hand_calculation():
    result = ranking_metrics(["irrelevant", "a", "b"], {"a", "b"}, 3)
    assert result["precision_at_k"] == pytest.approx(2/3)
    assert result["recall_at_k"] == 1
    assert result["mrr_at_k"] == 0.5
    assert result["ap_at_k"] == pytest.approx((0.5+2/3)/2)
    assert ranking_metrics([], {"a"}, 3)["ndcg_at_k"] == 0
    with pytest.raises(ValueError):
        ranking_metrics(["a", "a"], {"a"}, 3)
