"""Baseline comparison keeps the baseline's compact metric fields."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from ml_engine.models.transformer.experiment import (
    _baseline_metric_subset,
    _build_baseline_comparison,
    _numeric_delta,
)

BASELINE_REPORT = Path("ml_engine/docs/reports/baseline_v1/run.json")


def _baseline() -> dict:
    return json.loads(BASELINE_REPORT.read_text(encoding="utf-8"))


def test_baseline_metric_subset_preserves_flat_ece() -> None:
    baseline = _baseline()
    selected = next(
        model
        for model in baseline["models"]
        if model["model_id"] == baseline["selection"]["selected_model_id"]
    )
    subset = _baseline_metric_subset(selected["validation_metrics"])
    assert subset is not None
    assert subset["calibration_ece_top_label"] == (
        selected["validation_metrics"]["calibration_ece_top_label"]
    )
    assert subset["f1_macro"] == selected["validation_metrics"]["f1_macro"]
    assert _baseline_metric_subset(None) is None


def test_numeric_delta_reports_ece_difference() -> None:
    delta = _numeric_delta(
        {"f1_macro": 0.5, "calibration_ece_top_label": 0.2},
        {"f1_macro": 0.4, "calibration_ece_top_label": 0.3},
    )
    assert delta["f1_macro"] == 0.5 - 0.4
    assert abs(delta["calibration_ece_top_label"] - (0.2 - 0.3)) < 1e-12
    assert delta["roc_auc_macro"] is None


def test_baseline_comparison_includes_calibration_delta() -> None:
    baseline = _baseline()
    selection = {"selected_model_id": "fake-transformer"}
    result = SimpleNamespace(
        model_id="fake-transformer",
        validation_metrics={
            "f1_macro": 0.55,
            "calibration": {"ece": 0.10},
        },
        test_metrics={
            "f1_macro": 0.45,
            "calibration": {"ece": 0.15},
        },
    )
    comparison = _build_baseline_comparison(baseline, selection, [result])
    assert comparison is not None
    validation = comparison["validation"]
    assert validation["baseline"]["calibration_ece_top_label"] is not None
    assert validation["delta_transformer_minus_baseline"][
        "calibration_ece_top_label"
    ] is not None
    test = comparison["test"]
    assert test["baseline"]["calibration_ece_top_label"] is not None
    assert test["delta_transformer_minus_baseline"][
        "calibration_ece_top_label"
    ] is not None
