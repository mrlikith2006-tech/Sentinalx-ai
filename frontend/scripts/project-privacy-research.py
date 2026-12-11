"""Copy only Qwen's aggregate synthetic privacy research measurements."""

import json
from pathlib import Path

root = Path(__file__).resolve().parents[2]
source = root / "knowledge_security/research/results"


def read(name):
    data = json.loads((source / name).read_text(encoding="utf-8"))
    if data["synthetic_only"] is not True:
        raise ValueError("Only synthetic studies may enter the frontend projection")
    return data


def pick(row, keys):
    return {key: row[key] for key in keys}


pii = read("pii_synthetic_v1.json")
redaction = read("redaction_synthetic_v1.json")
multimodal = read("benchmark_v1.json")["experiments"]["exp10_text_vs_multimodal"]
detection_keys = ("tp", "fp", "fn", "precision", "recall", "f1")
report = {
    "report_version": "1.0.0",
    "provenance": "qwen_committed_synthetic_studies",
    "sources": ["pii_synthetic_v1.json", "redaction_synthetic_v1.json", "benchmark_v1.json (E10)"],
    "detection": {
        **pick(pii, ("cases", "detector", "ner_evaluation")),
        "overall": pick(pii["metrics"]["overall"], detection_keys),
        "languages": [
            {"language": label, **pick(row, detection_keys)}
            for label, row in pii["metrics"]["by_language"].items()
        ],
        "entities": [
            {"type": label, **pick(row, detection_keys)}
            for label, row in pii["metrics"]["by_entity_type"].items()
        ],
    },
    "redaction": [
        pick(row, ("policy", "cases", "residual_detection_rate", "verbatim_leak_rate",
                   "review_rate", "entities_transformed", "mean_length_ratio", "latency_ms_p95"))
        for row in redaction["policies"]
    ],
    "multimodal": pick(multimodal, ("text_doc_entities", "text_doc_status", "image_doc_status", "multimodal_coverage")),
    "limitations": [
        "Small synthetic pilot. Detector results are for built-in rules and cover only the fixture languages and entity categories.",
        "Output length ratio is a utility proxy. The study did not measure semantic preservation.",
        "Residual detection and exact substring checks are limited to these fixtures and policies.",
        "The multimodal experiment reports format and metadata assessment coverage, not general image privacy accuracy.",
    ],
}
destination = root / "frontend/src/components/privacy-center/research.json"
destination.parent.mkdir(parents=True, exist_ok=True)
destination.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
