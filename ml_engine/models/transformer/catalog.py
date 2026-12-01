"""Verified shortlist of pretrained encoders for the transformer experiment.

The values below were read from the public Hugging Face model API and model
``config.json`` on 2026-12-01. Revisions are immutable commit identifiers at
that point in time. The catalogue is a selection input, not a performance
claim, and it does not replace licence or security review.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from ml_engine.models.transformer.config import ModelCandidate

VERIFIED_AT = "2026-12-01"
_CATALOG: tuple[ModelCandidate, ...] = (
    ModelCandidate(
        model_id="distilbert-base-uncased",
        hf_model_id="distilbert/distilbert-base-uncased",
        architecture="distilbert",
        license_id="apache-2.0",
        revision="12040accade4e8a0f71eabdb258fecc2e7e948be",
        parameters_millions=66.98553,
        layers=6,
        hidden_size=768,
        max_sequence_length=512,
        weight_download_mb=255.5,
        rationale=(
            "Lowest-cost six-layer encoder in the shortlist; suitable as the "
            "compute floor for a 48-record fine-tuning experiment."
        ),
        verified_at=VERIFIED_AT,
    ),
    ModelCandidate(
        model_id="bert-base-uncased",
        hf_model_id="google-bert/bert-base-uncased",
        architecture="bert",
        license_id="apache-2.0",
        revision="86b5e0934494bd15c9632b12f734a8a67f723594",
        parameters_millions=110.106428,
        layers=12,
        hidden_size=768,
        max_sequence_length=512,
        weight_download_mb=420.0,
        rationale=(
            "Standard twelve-layer bidirectional reference with a widely "
            "audited tokenizer and implementation."
        ),
        verified_at=VERIFIED_AT,
    ),
    ModelCandidate(
        model_id="roberta-base",
        hf_model_id="FacebookAI/roberta-base",
        architecture="roberta",
        license_id="mit",
        revision="e2da8e2f811d1448a5b465c236feacd80ffbac7b",
        parameters_millions=124.697947,
        layers=12,
        hidden_size=768,
        max_sequence_length=514,
        weight_download_mb=475.7,
        rationale=(
            "Robustly pretrained BPE encoder; tests whether byte-pair "
            "tokenization changes behaviour on short security-event text."
        ),
        verified_at=VERIFIED_AT,
    ),
    ModelCandidate(
        model_id="deberta-v3-base",
        hf_model_id="microsoft/deberta-v3-base",
        architecture="deberta-v2",
        license_id="mit",
        revision="8ccc9b6f36199bec6961081d44eb72fb3f7353f3",
        parameters_millions=184.0,
        layers=12,
        hidden_size=768,
        max_sequence_length=512,
        weight_download_mb=354.0,
        parameter_count_source="architecture_estimate",
        requires_sentencepiece=True,
        rationale=(
            "Disentangled-attention encoder with strong natural-language "
            "inference results; included as the highest-capacity candidate."
        ),
        verified_at=VERIFIED_AT,
    ),
    ModelCandidate(
        model_id="modernbert-base",
        hf_model_id="answerdotai/ModernBERT-base",
        architecture="modernbert",
        license_id="apache-2.0",
        revision="8949b909ec900327062f0ebf497f51aef5e6f0c8",
        parameters_millions=149.655232,
        layers=22,
        hidden_size=768,
        max_sequence_length=8192,
        weight_download_mb=570.9,
        rationale=(
            "Recent long-context encoder with rotary positions and alternating "
            "attention; tests a modern architecture at moderate parameter cost."
        ),
        verified_at=VERIFIED_AT,
    ),
)


def verified_model_catalog() -> tuple[ModelCandidate, ...]:
    """Return the immutable, pre-registered candidate shortlist."""
    return _CATALOG


def catalog_snapshot() -> list[dict[str, Any]]:
    """Return a JSON-safe selection matrix suitable for reports and tests."""
    return [candidate.model_dump(mode="json") for candidate in _CATALOG]


def catalog_fingerprint() -> str:
    payload = json.dumps(catalog_snapshot(), sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def candidate_by_id(model_id: str) -> ModelCandidate:
    for candidate in _CATALOG:
        if candidate.model_id == model_id:
            return candidate
    raise KeyError(f"unknown candidate {model_id!r}")
