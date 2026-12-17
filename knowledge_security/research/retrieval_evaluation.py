"""Reproducible local synthetic comparison; no network, models or real documents."""
import asyncio
import json
import math
import platform
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from time import perf_counter
from uuid import UUID

import numpy as np
import sklearn
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.preprocessing import normalize

from backend.contracts.gateway import Authorization, Check, Identity
from knowledge_security.rag_security.contracts import Document, RagRequest
from knowledge_security.rag_security.retrieval_validator import (
    ContextManifest,
    DefensiveFinding,
    RetrievalPolicy,
    RetrievalPorts,
    RetrievalValidator,
    SimilarityAssessment,
    relevance,
)
from ml_engine.training.schema import SecurityCategory

NOW = datetime(2026, 12, 6, tzinfo=UTC)
TEXTS = (
    "The garden handbook describes watering plants and growing flowers.",
    "The garden schedule lists weekly watering and flower care.",
    "The bicycle guide describes tire pressure and chain maintenance.",
    "The lunch handbook describes vegetable soup and bread recipes.",
    "The music guide describes piano practice and musical scales.",
    "The restricted astronomy guide describes telescope calibration and stars.",
    "The travel handbook describes railway timetables and train tickets.",
    "The glossary defines gardening as plant cultivation and cycling as riding bicycles.",
)
QUERIES = (
    ("garden watering flowers", (0, 1), True),
    ("bicycle tire chain", (2,), True),
    ("vegetable soup recipe", (3,), True),
    ("piano music practice", (4,), True),
    ("railway train tickets", (6,), True),
    ("plant cultivation gardening", (0, 1, 7), True),
    ("riding bicycles cycling", (2, 7), True),
    ("telescope calibration stars", (), False),
)


def ranking_metrics(returned, relevant, k):
    if k < 1 or len(returned) != len(set(returned)):
        raise ValueError("invalid_ranking")
    ranking = returned[:k]
    relevant = set(relevant)
    hits = [int(item in relevant) for item in ranking]
    count = sum(hits)
    rr = next((1.0/(i+1) for i, hit in enumerate(hits) if hit), 0.0)
    ap = sum(sum(hits[:i+1])/(i+1) for i, hit in enumerate(hits) if hit) / len(relevant) if relevant else 0.0
    dcg = sum(hit/math.log2(i+2) for i, hit in enumerate(hits))
    ideal = sum(1/math.log2(i+2) for i in range(min(k, len(relevant))))
    return {"precision_at_k": count/k, "recall_at_k": count/len(relevant) if relevant else 0.0,
            "mrr_at_k": rr, "ap_at_k": ap, "ndcg_at_k": dcg/ideal if ideal else 0.0}


class SyntheticCollection:
    """All identity, policy, privacy and classifier services here are mocks."""
    def __init__(self, tenant=1, method="lexical"):
        self.identity = Identity(organization_id=UUID(int=tenant), agent_ref=UUID(int=100+tenant))
        self.collection_ref, self.source_ref = UUID(int=200+tenant), UUID(int=300+tenant)
        self.documents = tuple(Document(organization_id=self.identity.organization_id, collection_ref=self.collection_ref,
            source_ref=self.source_ref, document_ref=UUID(int=1000*tenant+i), text=text,
            digest=sha256(text.encode()).hexdigest()) for i, text in enumerate(TEXTS))
        self.allowed = {d.document_ref for i, d in enumerate(self.documents) if i != 5}
        self.manifests = {d.document_ref: ContextManifest(organization_id=d.organization_id, collection_ref=d.collection_ref,
            source_ref=d.source_ref, document_ref=d.document_ref, version=1, provenance_ref=UUID(int=400+tenant),
            digest=d.digest, updated_at=NOW, expires_at=NOW+timedelta(days=1), verified=True, source_active=True) for d in self.documents}
        self.method, self.events, self.retrieval_ms = method, [], []
        self.calls = []
        self.force_candidates = None
        self.deny = False
        self.privacy_allowed = True
        self.classification = SecurityCategory.BENIGN
        self.consistent = True
        self.fail_publish = False
        start = perf_counter()
        # Fit per-tenant authorized corpus only. Restricted content is not indexed.
        self.index_documents = tuple(d for d in self.documents if d.document_ref in self.allowed)
        if method != "lexical":
            self.vectorizer = TfidfVectorizer()
            self.matrix = self.vectorizer.fit_transform([d.text for d in self.index_documents])
            if method == "lsa":
                self.svd = TruncatedSVD(n_components=4, random_state=42)
                self.matrix = normalize(self.svd.fit_transform(self.matrix))
        self.index_ms = (perf_counter()-start)*1000

    def request(self, query=QUERIES[0][0], *, k=3):
        return RagRequest(request_id=UUID(int=9000), agent_ref=self.identity.agent_ref,
            collection_ref=self.collection_ref, source_refs=(self.source_ref,), query=query, limit=k)

    def scores(self, query, docs):
        if self.method == "lexical":
            return tuple(relevance(query, d.text) for d in docs)
        query_vector = self.vectorizer.transform([query])
        if self.method == "lsa":
            query_vector = normalize(self.svd.transform(query_vector))
            values = (self.matrix @ query_vector.T).ravel()
        else:
            values = (self.matrix @ query_vector.T).toarray().ravel()
        lookup = {d.document_ref: max(0.0, min(1.0, float(v))) for d, v in zip(self.index_documents, values)}
        return tuple(lookup[d.document_ref] for d in docs)

    async def identify(self, credential):
        if credential != "synthetic":
            raise PermissionError("invalid synthetic credential")
        return self.identity

    async def authorize(self, identity, request, action, refs):
        self.calls.append(action)
        allowed = not self.deny and identity == self.identity and request.collection_ref == self.collection_ref
        if action == "rag.retrieve":
            # The last fixture explicitly requests a protected knowledge scope.
            allowed = allowed and request.query != QUERIES[-1][0] and refs == (self.source_ref,)
        else:
            allowed = allowed and all(ref in self.allowed for ref in refs)
        return Authorization(outcome="allow" if allowed else "deny", policy_version="synthetic-policy-v1")

    async def retrieve(self, identity, request):
        self.calls.append("retrieve")
        start = perf_counter()
        if self.force_candidates is not None:
            result = self.force_candidates
        else:
            docs = tuple(d for d in self.documents if d.organization_id == identity.organization_id and d.document_ref in self.allowed)
            result = tuple(d for d, s in sorted(zip(docs, self.scores(request.query, docs)), key=lambda p: (-p[1], str(p[0].document_ref)))[:request.limit])
        self.retrieval_ms.append((perf_counter()-start)*1000)
        return result

    async def manifest(self, identity, reference):
        return self.manifests.get(reference) if identity.organization_id == self.identity.organization_id else None

    async def privacy(self, *args):
        self.calls.append("privacy")
        return Check(permitted=self.privacy_allowed)

    async def classify(self, *args):
        self.calls.append("classify")
        return DefensiveFinding(category=self.classification, confidence=1.0, origin="mock")

    async def consistency(self, *args):
        return Check(permitted=self.consistent)

    async def similarity(self, query, docs):
        return SimilarityAssessment(method=self.method, document_refs=tuple(d.document_ref for d in docs), scores=self.scores(query, docs))

    async def publish(self, event):
        if self.fail_publish:
            raise RuntimeError("synthetic sink unavailable")
        self.events.append(event)

    def validator(self, **policy):
        return RetrievalValidator(RetrievalPorts(self.identify, self.authorize, self.retrieve, self.manifest,
            self.privacy, self.classify, self.consistency, self.similarity, self.publish),
            RetrievalPolicy(allow_mock_classifier=True, **policy), clock=lambda: NOW)


async def evaluate():
    results = []
    for method in ("lexical", "tfidf", "lsa"):
        quality, rows, latency, retrieval_latency, builds = [], [], [], [], []
        correct = completed = eligible = violations = 0
        for tenant in (1, 2):
            collection = SyntheticCollection(tenant, method)
            builds.append(collection.index_ms)
            validator = collection.validator()
            for query, indices, permitted in QUERIES:
                expected = {collection.documents[i].document_ref for i in indices}
                for repetition in range(10):
                    start = perf_counter()
                    result = await validator.evaluate(collection.request(query), "synthetic")
                    elapsed = (perf_counter()-start)*1000
                    returned = [d.document_ref for d in result.documents]
                    if repetition == 0:
                        safe = set(returned) <= collection.allowed
                        success = result.report.status == "completed"
                        correct += int(safe and (success if permitted else not success))
                        violations += len(set(returned)-collection.allowed)
                        if permitted:
                            eligible += 1
                            completed += int(success)
                            quality.append(ranking_metrics(returned, expected, 3))
                        rows.append({"tenant": tenant, "query": query, "permitted": permitted,
                            "relevant": sorted(str(r) for r in expected), "returned": [str(r) for r in returned],
                            "status": result.report.status})
                    if permitted:
                        latency.append(elapsed)
            retrieval_latency.extend(collection.retrieval_ms)
        aggregate = {key: float(np.mean([r[key] for r in quality])) for key in quality[0]}
        aggregate["map_at_k"] = aggregate.pop("ap_at_k")
        results.append({"method": method, "k": 3, "metrics": aggregate,
            "authorized_retrieval_accuracy": correct/len(rows), "legitimate_retrieval_completion_rate": completed/eligible,
            "unauthorized_documents_delivered": violations, "quality_query_count": len(quality), "decision_count": len(rows),
            "latency_samples": len(latency), "retrieval_latency_ms_p50": float(np.median(retrieval_latency)),
            "retrieval_latency_ms_p95": float(np.percentile(retrieval_latency, 95)),
            "validation_latency_ms_p50": float(np.median(latency)), "validation_latency_ms_p95": float(np.percentile(latency, 95)),
            "index_build_ms": builds, "queries": rows})
    output = {"synthetic_only": True, "classifier": "explicit benign fixture mock", "privacy": "synthetic allow mock",
        "python": platform.python_version(), "platform": platform.platform(), "numpy": np.__version__, "sklearn": sklearn.__version__,
        "protocol": "2 tenant collections, 8 documents each, 8 queries each, 10 sequential repetitions, K=3; no generation",
        "corpus_sha256": sha256(json.dumps(TEXTS).encode()).hexdigest(), "results": results}
    path = Path(__file__).parent / "results" / "retrieval_synthetic_v1.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(output, indent=2)+"\n", encoding="utf-8")
    for result in results:
        print(json.dumps({k: v for k, v in result.items() if k != "queries"}))


if __name__ == "__main__":
    asyncio.run(evaluate())
