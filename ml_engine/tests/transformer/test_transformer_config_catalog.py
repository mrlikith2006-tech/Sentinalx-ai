"""Frozen transformer experiment configuration and verified catalogue."""
from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from ml_engine.models.transformer.catalog import (
    catalog_fingerprint,
    catalog_snapshot,
    verified_model_catalog,
)
from ml_engine.models.transformer.config import (
    TransformerExperimentConfig,
    default_experiment_config,
    load_experiment_config,
    write_experiment_config,
)


def test_default_experiment_is_preregistered_and_stable() -> None:
    config = default_experiment_config()
    assert len(config.candidates) == 5
    assert len(config.selected_candidates()) == 5
    assert config.experiment_id == "transformer-v1"
    assert config.primary_metric == "macro_f1"
    assert config.selection_policy.startswith("Highest validation macro-F1")
    assert config.fingerprint() == default_experiment_config().fingerprint()
    identifiers = [candidate.model_id for candidate in config.candidates]
    assert identifiers == [
        "distilbert-base-uncased",
        "bert-base-uncased",
        "roberta-base",
        "deberta-v3-base",
        "modernbert-base",
    ]


def test_catalogue_records_verified_provenance() -> None:
    candidates = verified_model_catalog()
    assert len(candidates) == 5
    revisions = {candidate.revision for candidate in candidates}
    assert len(revisions) == 5
    assert all(revision and len(revision) == 40 for revision in revisions)
    assert {candidate.license_id for candidate in candidates} == {
        "apache-2.0",
        "mit",
    }
    assert all(candidate.weight_download_mb > 0 for candidate in candidates)
    assert all(candidate.verified_at == "2026-12-01" for candidate in candidates)
    snapshot = catalog_snapshot()
    assert len(snapshot) == 5
    assert catalog_fingerprint() == catalog_fingerprint()
    assert all(item["hf_model_id"].count("/") == 1 for item in snapshot)
    deberta = next(
        item for item in candidates if item.model_id == "deberta-v3-base"
    )
    assert deberta.requires_sentencepiece is True
    assert deberta.parameter_count_source == "architecture_estimate"


def test_config_fingerprint_changes_with_policy() -> None:
    config = default_experiment_config()
    changed = config.model_copy(
        update={
            "training": config.training.model_copy(update={"max_length": 96})
        }
    )
    assert changed.fingerprint() != config.fingerprint()
    assert (
        config.model_copy(update={"limitations": ()}).fingerprint()
        == config.fingerprint()
    )


def test_config_rejects_length_above_candidate_limit() -> None:
    with pytest.raises(ValidationError):
        TransformerExperimentConfig(
            preprocessing=default_experiment_config().preprocessing,
            candidates=verified_model_catalog(),
            training=default_experiment_config().training.model_copy(
                update={"max_length": 600}
            ),
        )


def test_config_requires_matching_seed() -> None:
    base = default_experiment_config()
    with pytest.raises(ValidationError):
        TransformerExperimentConfig(
            seed=7,
            preprocessing=base.preprocessing,
            candidates=base.candidates,
            training=base.training,
        )


def test_config_roundtrip(tmp_path) -> None:
    config = default_experiment_config()
    path = tmp_path / "transformer_v1.json"
    write_experiment_config(config, path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["experiment_id"] == "transformer-v1"
    assert len(payload["candidates"]) == 5
    loaded = load_experiment_config(path)
    assert loaded.fingerprint() == config.fingerprint()
    assert loaded.limitations == config.limitations
