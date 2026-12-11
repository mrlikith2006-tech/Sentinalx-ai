"""Synthetic assessment builders — risk, behavioral, graph, model, privacy.

These produce *advisory evidence shapes*: scores, confidence, coverage,
uncertainty and provenance. They are never authorization inputs and never
represent real model output.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime

from .synthetic import (
    SYNTHETIC_CONTENT,
    SYNTHETIC_LICENSE,
    _default_uuid,
    _digest,
    _now,
)


def _stable_score(seed: str, lo: float, hi: float) -> float:
    bucket = int(hashlib.sha256(seed.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    return round(lo + (hi - lo) * bucket, 4)


def make_risk_assessment(
    *,
    assessment_id: uuid.UUID | None = None,
    org_id: uuid.UUID | None = None,
    subject_ref: str = "agent-synthetic-01",
    risk_level: str = "medium",
) -> dict:
    """Synthetic risk assessment — evidence only, never a grant."""
    aid = assessment_id or _default_uuid()
    seed = f"risk:{aid}"
    return {
        "assessment_id": str(aid),
        "organization_id": str(org_id or _default_uuid()),
        "subject_ref": subject_ref,
        "risk_level": risk_level,
        "score": _stable_score(seed, 0.05, 0.95),
        "confidence": _stable_score(seed + ":conf", 0.4, 0.95),
        "coverage": _stable_score(seed + ":cov", 0.3, 0.9),
        "freshness": "current",
        "factors": [
            {"name": "synthetic_signal_a", "weight": 0.4, "direction": "increase"},
            {"name": "synthetic_signal_b", "weight": 0.2, "direction": "decrease"},
        ],
        "missing_signals": [],
        "assessed_at": _now(),
        "synthetic": True,
        "advisory_only": True,
    }


def make_behavioral_assessment(
    *,
    assessment_id: uuid.UUID | None = None,
    agent_ref: str = "agent-synthetic-01",
    deviation: float = 0.3,
) -> dict:
    """Synthetic behavioral-fingerprint assessment (proxy shape)."""
    aid = assessment_id or _default_uuid()
    return {
        "assessment_id": str(aid),
        "agent_ref": agent_ref,
        "baseline_version": "synthetic-baseline-1",
        "deviation_score": deviation,
        "anomaly_label": "nominal" if deviation < 0.5 else "review",
        "window": {"from": _now(), "to": _now(), "events": 42},
        "confidence": 0.7,
        "coverage": 0.8,
        "limitations": ["synthetic proxy — not a persistent fingerprint"],
        "synthetic": True,
        "advisory_only": True,
    }


def make_graph_assessment(
    *,
    assessment_id: uuid.UUID | None = None,
    org_id: uuid.UUID | None = None,
    node_count: int = 12,
    edge_count: int = 18,
) -> dict:
    """Synthetic graph-intelligence result — topology summary only."""
    aid = assessment_id or _default_uuid()
    return {
        "assessment_id": str(aid),
        "organization_id": str(org_id or _default_uuid()),
        "node_count": node_count,
        "edge_count": edge_count,
        "communities": 3,
        "risk_concentration": _stable_score(f"graph:{aid}", 0.0, 1.0),
        "notable_nodes": [f"node-{i:02d}" for i in range(min(3, node_count))],
        "provenance": {"snapshot_id": f"snap-{aid.hex[:8]}", "synthetic": True},
        "synthetic": True,
        "advisory_only": True,
    }


def make_model_prediction(
    *,
    prediction_id: uuid.UUID | None = None,
    model_ref: str = "synthetic-model-v0",
    label: str = "benign",
    confidence: float = 0.82,
) -> dict:
    """Synthetic model prediction — advisory output shape."""
    pid = prediction_id or _default_uuid()
    return {
        "prediction_id": str(pid),
        "model_ref": model_ref,
        "model_version": "0.0.0-synthetic",
        "label": label,
        "confidence": confidence,
        "uncertainty": round(1.0 - confidence, 4),
        "coverage": 0.75,
        "abstained": confidence < 0.5,
        "advisory_only": True,
        "predicted_at": _now(),
        "synthetic": True,
    }


def make_model_explanation(
    *,
    explanation_id: uuid.UUID | None = None,
    prediction_id: uuid.UUID | None = None,
    method: str = "shapley",
) -> dict:
    """Synthetic explanation record — feature attributions, not causes."""
    eid = explanation_id or _default_uuid()
    return {
        "explanation_id": str(eid),
        "prediction_id": str(prediction_id or _default_uuid()),
        "method": method,
        "attributions": [
            {"feature": "synthetic_feature_a", "value": 0.35},
            {"feature": "synthetic_feature_b", "value": -0.12},
            {"feature": "synthetic_feature_c", "value": 0.08},
        ],
        "faithfulness_score": 0.71,
        "stability_score": 0.66,
        "limitations": ["synthetic fixture — no causal claim"],
        "synthetic": True,
    }


def make_vector_result(
    *,
    query: str = "synthetic query",
    org_id: uuid.UUID | None = None,
    hits: int = 3,
) -> dict:
    """Synthetic vector-retrieval response — scored candidates, org-scoped."""
    oid = org_id or _default_uuid()
    return {
        "organization_id": str(oid),
        "query_digest": _digest(query),
        "hits": [
            {
                "record_id": f"vec-{_digest(f'{oid}:{query}:{i}')[:12]}",
                "document_id": f"doc-{_digest(f'{oid}:{i}')[:12]}",
                "score": round(0.9 - 0.1 * i, 4),
                "metadata": {"classification": "internal", "synthetic": True},
            }
            for i in range(hits)
        ],
        "truncated": False,
        "synthetic": True,
    }


def make_privacy_assessment(
    *,
    assessment_id: uuid.UUID | None = None,
    org_id: uuid.UUID | None = None,
    decision: str = "allow",
    detected_entities: int = 0,
) -> dict:
    """Synthetic privacy-engine outcome (allow/redact/block shape)."""
    aid = assessment_id or _default_uuid()
    return {
        "assessment_id": str(aid),
        "organization_id": str(org_id or _default_uuid()),
        "decision": decision,
        "data_classification": "internal",
        "detected_entity_count": detected_entities,
        "entity_types": ["synthetic.person.name"] if detected_entities else [],
        "purpose": "synthetic-evaluation",
        "policy_version": "synthetic-privacy-1",
        "risk_signals": [],
        "assessed_at": _now(),
        "synthetic": True,
    }


def make_redaction_result(
    *,
    result_id: uuid.UUID | None = None,
    method: str = "MASK",
    residual_entities: int = 0,
) -> dict:
    """Synthetic redaction outcome — residual count is the key invariant."""
    rid = result_id or _default_uuid()
    return {
        "result_id": str(rid),
        "method": method,
        "input_sha256": _digest(f"redact-in:{rid}"),
        "output_sha256": _digest(f"redact-out:{rid}"),
        "entities_removed": 2,
        "residual_entities": residual_entities,
        "review_required": residual_entities > 0,
        "utility_ratio": 0.87,
        "content_sample": SYNTHETIC_CONTENT,
        "synthetic": True,
        "license": SYNTHETIC_LICENSE,
    }
