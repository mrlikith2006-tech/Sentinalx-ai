"""Project Qwen's committed aggregate metrics without copying queries or documents."""

import json
from pathlib import Path

root = Path(__file__).resolve().parents[2]
source = root / "knowledge_security/research/results"
retrieval = json.loads((source / "retrieval_synthetic_v1.json").read_text(encoding="utf-8"))
citation = json.loads((source / "citation_synthetic_v1.json").read_text(encoding="utf-8"))
assert retrieval["synthetic_only"] is True and citation["synthetic_only"] is True

projection = {
    "protocol": retrieval["protocol"],
    "corpus_sha256": retrieval["corpus_sha256"],
    "retrieval": [
        {key: row[key] for key in (
            "method", "k", "quality_query_count", "latency_samples",
            "retrieval_latency_ms_p50", "retrieval_latency_ms_p95",
        )} | {key: row["metrics"][key] for key in (
            "precision_at_k", "recall_at_k", "mrr_at_k", "ndcg_at_k",
        )}
        for row in retrieval["results"]
    ],
    "citation": {key: citation["metrics"][key] for key in (
        "cases", "citation_occurrences", "citation_precision_gold",
        "citation_precision_estimated", "state_accuracy", "unverifiable_gold_cases",
    )},
}
destination = root / "frontend/src/components/rag-security/benchmarks.json"
destination.parent.mkdir(parents=True, exist_ok=True)
destination.write_text(json.dumps(projection, indent=2) + "\n", encoding="utf-8")
