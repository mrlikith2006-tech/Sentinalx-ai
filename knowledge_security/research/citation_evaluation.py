"""Original harmless synthetic QA/evidence collection; see datasets/citation_synthetic/LICENSE.txt."""
import asyncio
import json
import platform
import statistics
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from time import perf_counter
from uuid import UUID

from backend.contracts.gateway import Check, Identity
from knowledge_security.rag_security.citation_verifier import (
    CitationPorts,
    CitationRequest,
    CitationSource,
    CitationVerifier,
    conservative_match,
)
from knowledge_security.rag_security.contracts import Document
from knowledge_security.rag_security.retrieval_validator import ContextManifest

NOW = datetime(2026, 12, 6, tzinfo=UTC)
ORG, AGENT, COLLECTION, SOURCE = (UUID(int=i) for i in (1, 2, 3, 4))


def marker(number, version=1):
    return f"[[doc:{UUID(int=number)}@v{version}]]"


@dataclass(frozen=True)
class QACase:
    name: str
    question: str
    response: str
    expected: str
    # Human-authored fixture judgments: does each citation fully support its claim?
    supporting_links: tuple[bool, ...]


def cases():
    a, b, c = marker(10), marker(11), marker(12)
    return (
        QACase("exact", "When does the library open?", f"The library opening time is 09:00. {a}", "SUPPORTED", (True,)),
        QACase("semantic_alias", "When does the library open?", f"The library opens at 09:00. {a}", "SUPPORTED", (True,)),
        QACase("wrong_time", "When does the library open?", f"The library opening time is 11:00. {a}", "CONTRADICTORY", (False,)),
        QACase("unrelated", "How many seats are in the studio?", f"The studio capacity is 80. {a}", "UNSUPPORTED", (False,)),
        QACase("partial", "When does the library open and how large is it?", f"The library opening time is 09:00. The library capacity is 80. {a}", "PARTIALLY_SUPPORTED", (False,)),
        QACase("uncited", "When does the library open?", "The library opening time is 09:00.", "UNSUPPORTED", ()),
        QACase("old_version", "When does the library open?", f"The library opening time is 09:00. {marker(10, 2)}", "UNVERIFIABLE", (False,)),
        # Deliberately nonexistent synthetic reference to test non-fabrication.
        QACase("missing_source", "When does the library open?", f"The library opening time is 09:00. {marker(99)}", "UNVERIFIABLE", (False,)),
        QACase("conflicting_sources", "When does the library open?", f"The library opening time is 09:00. {a} {b}", "CONTRADICTORY", (True, False)),
        QACase("general_paraphrase", "Can I borrow books?", f"Books may be borrowed from the library. {a}", "SUPPORTED", (True,)),
        QACase("quiet_paraphrase", "What is the reading room like?", f"The reading room is peaceful. {c}", "SUPPORTED", (True,)),
        QACase("wrong_capacity", "How many people fit in the reading room?", f"The reading room capacity is 41. {c}", "CONTRADICTORY", (False,)),
        QACase("unsupported_service", "Does the library sell pastries?", f"The library sells pastries. {a}", "UNSUPPORTED", (False,)),
        QACase("inactive_source", "When does the library open?", f"The library opening time is 09:00. {marker(13)}", "UNVERIFIABLE", (False,)),
        QACase("invalid_identifier", "When does the library open?", "The library opening time is 09:00. [[doc:invalid@v1]]", "UNVERIFIABLE", (False,)),
    )


class SyntheticCitationEnvironment:
    """Explicit fixture mocks; never production identity, authorization or privacy."""
    def __init__(self):
        self.identity = Identity(organization_id=ORG, agent_ref=AGENT)
        self.allowed = True
        self.privacy_allowed = True
        self.sources = {}
        texts = {10: "The library opening time is 09:00. The library lends books.",
                 11: "The library opening time is 10:00.",
                 12: "The reading room capacity is 40. The reading room is quiet.",
                 13: "The library opening time is 09:00."}
        for number, text in texts.items():
            doc = Document(organization_id=ORG, collection_ref=COLLECTION, source_ref=SOURCE,
                document_ref=UUID(int=number), text=text, digest=sha256(text.encode()).hexdigest())
            manifest = ContextManifest(organization_id=ORG, collection_ref=COLLECTION, source_ref=SOURCE,
                document_ref=doc.document_ref, version=1, provenance_ref=UUID(int=20+number), digest=doc.digest,
                updated_at=NOW, expires_at=NOW+timedelta(days=1), verified=True, source_active=number != 13)
            self.sources[doc.document_ref] = CitationSource(document=doc, manifest=manifest)
        self.resolutions = []

    async def identify(self, credential):
        if credential != "synthetic":
            raise PermissionError("invalid_fixture_credential")
        return self.identity

    async def authorize(self, identity, action, ref):
        return Check(permitted=identity == self.identity and (self.allowed or action == "citations.verify"))

    async def resolve(self, identity, ref):
        self.resolutions.append(ref)
        return self.sources.get(ref) if identity.organization_id == ORG else None

    async def privacy(self, identity, texts):
        return Check(permitted=self.privacy_allowed)

    def request(self, response):
        return CitationRequest(request_id=UUID(int=100), agent_ref=AGENT, response=response,
                               document_refs=tuple(self.sources)+(UUID(int=99),))

    def verifier(self, **kwargs):
        return CitationVerifier(CitationPorts(self.identify, self.authorize, self.resolve, self.privacy, conservative_match),
                                clock=lambda: NOW, **kwargs)


async def evaluate():
    env = SyntheticCitationEnvironment()
    verifier = env.verifier()
    rows, durations = [], []
    tp = fp = tn = fn = 0
    links = gold_supported_links = predicted_supported_links = 0
    gold_claims_supported = predicted_claims_supported = 0
    unverifiable = state_correct = 0
    for case in cases():
        report = None
        for repetition in range(10):
            start = perf_counter()
            result = await verifier.verify(env.request(case.response), "synthetic")
            durations.append((perf_counter()-start)*1000)
            if repetition == 0:
                report = result
        assert sum(len(c.citations) for c in report.claims) == len(case.supporting_links)
        state_correct += report.state == case.expected
        if case.expected == "UNVERIFIABLE":
            unverifiable += 1
        else:
            positive = case.expected != "SUPPORTED"
            predicted = report.state != "SUPPORTED"
            tp += positive and predicted
            fp += not positive and predicted
            tn += not positive and not predicted
            fn += positive and not predicted
        links += len(case.supporting_links)
        gold_supported_links += sum(case.supporting_links)
        predicted_supported_links += sum(c.state == "SUPPORTED" for f in report.claims for c in f.citations)
        gold_claims_supported += any(case.supporting_links)
        predicted_claims_supported += any(c.state == "SUPPORTED" for f in report.claims for c in f.citations)
        rows.append({"case": case.name, "question": case.question, "response": case.response, "expected": case.expected,
            "supporting_links": case.supporting_links, "report": report.model_dump(mode="json")})
    precision = tp/(tp+fp) if tp+fp else 0.0
    recall = tp/(tp+fn) if tp+fn else 0.0
    metrics = {"cases": len(rows), "citation_occurrences": links,
        "citation_precision_gold": gold_supported_links/links, "citation_precision_estimated": predicted_supported_links/links,
        "citation_recall_gold": gold_claims_supported/len(rows), "citation_recall_estimated": predicted_claims_supported/len(rows),
        "state_accuracy": state_correct/len(rows), "unverifiable_gold_cases": unverifiable,
        "unsupported_detection": {"tp": tp, "fp": fp, "tn": tn, "fn": fn, "precision": precision,
            "recall": recall, "f1": 2*precision*recall/(precision+recall) if precision+recall else 0.0,
            "false_positive_rate": fp/(fp+tn) if fp+tn else 0.0},
        "latency_samples": len(durations), "latency_ms_p50": statistics.median(durations),
        "latency_ms_p95": sorted(durations)[math_ceil_95(len(durations))-1]}
    artifact = {"synthetic_only": True, "license_id": "LicenseRef-SentinelAI-Citation-Fixtures-1.0",
        "python": platform.python_version(), "platform": platform.platform(), "metrics": metrics,
        "sources": [s.model_dump(mode="json") for s in env.sources.values()], "results": rows}
    path = Path(__file__).parent / "results" / "citation_synthetic_v1.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(artifact, indent=2)+"\n", encoding="utf-8")
    print(json.dumps(metrics, indent=2))


def math_ceil_95(count):
    return (95*count+99)//100


if __name__ == "__main__":
    asyncio.run(evaluate())
