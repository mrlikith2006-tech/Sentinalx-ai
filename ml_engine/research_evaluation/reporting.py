"""Markdown, JSON and SVG evidence generation for the research evaluation."""

from __future__ import annotations

import hashlib
import json
import math
import platform
import subprocess
import sys
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from typing import Any

from ml_engine.research_evaluation import charts
from ml_engine.research_evaluation.common import json_safe
from ml_engine.research_evaluation.config import ResearchSettings
from ml_engine.research_evaluation.stats import format_p

ACCEPTED_STATUSES = {"completed", "completed_frozen"}
DEFAULT_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("F1 macro", "f1_macro", "float"),
    ("Precision", "precision_macro", "float"),
    ("Recall", "recall_macro", "float"),
    ("FPR macro", "fpr_macro", "float"),
    ("FNR macro", "fnr_macro", "float"),
    ("PR-AUC", "pr_auc_macro", "float"),
    ("ECE", "ece_top_label", "float"),
    ("Latency ms", "latency_mean_ms", "float"),
)


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    return numeric if math.isfinite(numeric) else None


def _fmt(value: Any, digits: int = 3) -> str:
    numeric = _number(value)
    if numeric is None:
        return "n/a"
    if abs(numeric) >= 1_000_000:
        return f"{numeric:,.0f}"
    if abs(numeric) >= 1_000:
        return f"{numeric:,.1f}"
    return f"{numeric:.{digits}f}"


def _p(value: Any) -> str:
    numeric = _number(value)
    return format_p(numeric) if numeric is not None else "n/a"


def _mean(bundle: dict[str, Any], system_id: str, metric: str) -> float | None:
    entry = (bundle.get("systems", {}).get(system_id) or {}).get("metrics", {}).get(metric)
    return _number((entry or {}).get("mean"))


def _summary(bundle: dict[str, Any], system_id: str, metric: str) -> dict[str, Any]:
    return ((bundle.get("systems", {}).get(system_id) or {}).get("metrics", {}).get(metric)) or {}


def _cell(summary: dict[str, Any], kind: str = "float") -> str:
    mean = _number(summary.get("mean"))
    if mean is None:
        return "n/a"
    if kind == "int":
        return f"{mean:,.0f}"
    rendered = _fmt(mean, 3)
    low = _number(summary.get("ci_low"))
    high = _number(summary.get("ci_high"))
    if low is not None and high is not None and (summary.get("n") or 0) > 1:
        return f"{rendered} [{_fmt(low, 3)}, {_fmt(high, 3)}]"
    return rendered


def _accepted_trials(bundle: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        trial
        for trial in bundle.get("trials", [])
        if trial.get("status") in ACCEPTED_STATUSES
    ]


def _counts(bundle: dict[str, Any]) -> dict[str, int]:
    result = {"completed": 0, "completed_frozen": 0, "failed": 0, "skipped": 0}
    for trial in bundle.get("trials", []):
        status = str(trial.get("status", "failed"))
        result[status] = result.get(status, 0) + 1
    result["accepted"] = result["completed"] + result["completed_frozen"]
    return result


def _status_line(bundle: dict[str, Any]) -> str:
    counts = _counts(bundle)
    seeds = ", ".join(str(seed) for seed in bundle.get("seeds", [])) or "none"
    return (
        f"{counts['accepted']}/{len(bundle.get('seeds', []))} accepted trials; "
        f"failed={counts['failed']}, skipped={counts['skipped']}; seeds: {seeds}."
    )


def _systems_table(
    bundle: dict[str, Any],
    columns: tuple[tuple[str, str, str], ...] = DEFAULT_COLUMNS,
) -> str:
    header = "| System | n | " + " | ".join(item[0] for item in columns) + " |"
    separator = "|---|---:|" + "|".join("---:" for _ in columns) + "|"
    lines = [header, separator]
    for system_id in sorted(bundle.get("systems", {})):
        entry = bundle["systems"][system_id]
        cells = [_cell(entry["metrics"].get(key, {}), kind) for _, key, kind in columns]
        lines.append(
            f"| `{system_id}` | {entry.get('n_trials', 0)} | " + " | ".join(cells) + " |"
        )
    if len(lines) == 2:
        lines.append("| _no measured systems_ | 0 | " + " | ".join("n/a" for _ in columns) + " |")
    return "\n".join(lines)


def _comparison_rows(bundle: dict[str, Any]) -> list[str]:
    lines = [
        "| Comparison | Level | Δ | 95% CI | p | Holm p | McNemar p | n | Reading |",
        "|---|---|---:|---|---:|---:|---:|---:|---|",
    ]
    for comparison in bundle.get("comparisons", []):
        difference = _number(comparison.get("difference"))
        low = _number(comparison.get("ci_low"))
        high = _number(comparison.get("ci_high"))
        interval = (
            f"{_fmt(low, 4)} to {_fmt(high, 4)}"
            if low is not None and high is not None
            else "n/a"
        )
        p_value = comparison.get("paired_t_p", comparison.get("p_value"))
        n = comparison.get("n_seeds", comparison.get("n_samples"))
        lines.append(
            f"| {comparison.get('label', comparison.get('comparison_id', 'comparison'))} "
            f"| {comparison.get('level', 'n/a')} "
            f"| {_fmt(difference, 4)} | {interval} | {_p(p_value)} "
            f"| {_p(comparison.get('p_holm')) if comparison.get('p_holm') is not None else 'n/a'} "
            f"| {_p(comparison.get('mcnemar_p')) if comparison.get('mcnemar_p') is not None else 'n/a'} "
            f"| {n if n is not None else 'n/a'} "
            f"| {comparison.get('significance', 'inconclusive')} |"
        )
    if len(lines) == 2:
        lines.append("| _no comparisons_ | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |")
    return lines


def _comparison_finding(comparison: dict[str, Any]) -> str:
    label = comparison.get("label", comparison.get("comparison_id", "comparison"))
    difference = _number(comparison.get("difference"))
    low = _number(comparison.get("ci_low"))
    high = _number(comparison.get("ci_high"))
    interval = (
        f"95% CI {_fmt(low, 4)} to {_fmt(high, 4)}"
        if low is not None and high is not None
        else "95% CI unavailable"
    )
    if comparison.get("level") == "record":
        p_value = _number(comparison.get("p_value"))
        mcnemar = _number(comparison.get("mcnemar_p"))
        adjusted_p = _number(comparison.get("p_holm"))
        if adjusted_p is not None and adjusted_p < 0.05:
            reading = "the Holm-adjusted paired record bootstrap interval excludes zero, but this is a single frozen artifact"
        elif p_value is not None and p_value < 0.05:
            reading = "the unadjusted paired record result does not remain below 0.05 after Holm correction; this is a single frozen artifact"
        else:
            reading = "the paired record interval does not establish a difference"
        return (
            f"- **{label}**: measured difference {_fmt(difference, 4)} "
            f"({interval}; bootstrap p={_p(p_value)}; Holm p={_p(adjusted_p)}; exact McNemar p={_p(mcnemar)}; "
            f"n={comparison.get('n_samples', 'n/a')}). {reading}."
        )
    p_value = _number(comparison.get("paired_t_p"))
    n_seeds = comparison.get("n_seeds")
    holm = _number(comparison.get("p_holm"))
    if comparison.get("significance") == "significant":
        reading = (
            "the paired t interval excludes zero under the reported test"
            + (f"; Holm-adjusted p={_p(holm)}" if holm is not None else "")
        )
    elif n_seeds is not None and int(n_seeds) < 5:
        reading = "inconclusive because fewer than five paired seeds are available"
    else:
        reading = (
            "no statistically detectable difference at alpha=0.05; the interval "
            "includes zero, which is not evidence of equivalence"
        )
    caveat = (
        " Exact two-sided Wilcoxon cannot reach p<0.05 with five pairs."
        if n_seeds == 5
        else ""
    )
    return (
        f"- **{label}**: {_fmt(difference, 4)} ({interval}; paired t p={_p(p_value)}; "
        f"Wilcoxon p={_p(comparison.get('wilcoxon_p'))}; n={n_seeds}). "
        f"{reading}.{caveat}"
    )


def _experiment_notes(bundle: dict[str, Any], chart_names: list[str]) -> list[str]:
    experiment = bundle.get("experiment_id")
    notes: list[str] = []
    if experiment == "exp02-traditional-vs-transformer":
        selected = (
            (bundle.get("meta") or {}).get("frozen_artifacts", {}).get(
                "selected_transformer"
            )
        )
        if selected:
            system = bundle.get("systems", {}).get(f"transformer:{selected}", {})
            meta = system.get("meta", {})
            notes.append(
                f"The validation-selected transformer was `{selected}`: "
                f"validation macro-F1 {_fmt(meta.get('validation_f1_macro'))}, "
                f"test macro-F1 {_fmt(meta.get('test_f1_macro'))}, "
                f"gap {_fmt(meta.get('validation_test_f1_gap'))}. This is a "
                "measured generalization gap on this split, not a causal claim "
                "about transformers in general."
            )
    if experiment == "exp03-individual-vs-hybrid":
        hybrid_full = (bundle.get("meta") or {}).get("hybrid_full") or {}
        if hybrid_full:
            notes.append(
                "The frozen hybrid full candidate scored test macro-F1 "
                f"{_fmt(hybrid_full.get('test', {}).get('f1_macro'))} with "
                f"UNKNOWN rate {_fmt(hybrid_full.get('test', {}).get('unknown_rate'))} "
                "and "
                f"{hybrid_full.get('test', {}).get('false_benign_on_high_risk')} "
                "false-benign high-risk calls. The validation-selected candidate "
                "was not necessarily the full hybrid ensemble."
            )
    if experiment == "exp04-behavioral-vs-nonbehavioral":
        notes.append(
            "The behavioral condition is the multi-agent behavior agent. No "
            "standalone `ml_engine/behavioral_analysis` implementation exists, "
            "so this is a proxy rather than an independent behavioral detector."
        )
    if experiment == "exp05-graph-vs-nongraph":
        notes.append(
            "The GCN and MLP were trained under the same reduced graph budget. "
            "The run also reports graph-statistical and degree-heuristic "
            "baselines, which are not learned neural comparators."
        )
    if experiment == "exp06-static-vs-adaptive":
        concept = _mean(bundle, "static:concept_abrupt", "post_drift_f1")
        adaptive = _mean(bundle, "adaptive:concept_abrupt", "post_drift_f1")
        retrains = _mean(bundle, "adaptive:concept_abrupt", "retrain_count")
        notes.append(
            "Concept drift: static post-drift macro-F1 "
            f"{_fmt(concept)}, adaptive {_fmt(adaptive)}, mean retrains "
            f"{_fmt(retrains, 1)}. The measured difference is reported above "
            "without post-hoc protocol changes."
        )
        detector_counts: dict[str, int] = {}
        for trial in _accepted_trials(bundle):
            delays = (
                (trial.get("meta") or {})
                .get("detector_delays", {})
                .get("concept_abrupt", {})
            )
            for detector, values in delays.items():
                if values.get("delay_samples") is not None:
                    detector_counts[detector] = detector_counts.get(detector, 0) + 1
        if not detector_counts:
            notes.append(
                "No marginal drift detector reported a non-null delay on the "
                "concept-abrupt stream in these trials; the adaptive policy's "
                "own degradation monitor is separate from those detectors."
            )
        else:
            notes.append(
                "Concept-abrupt detector delays were reported by: "
                + ", ".join(
                    f"`{name}` ({count} seeds)"
                    for name, count in sorted(detector_counts.items())
                )
                + "."
            )
    if experiment == "exp07-single-vs-multi-agent":
        multi = _mean(bundle, "multi_all", "f1_macro")
        singles = {
            name: _mean(bundle, name, "f1_macro")
            for name in ("threat_only", "behavior_only", "graph_only")
        }
        best_name, best_value = max(
            ((name, value) for name, value in singles.items() if value is not None),
            key=lambda item: item[1],
            default=("n/a", None),
        )
        notes.append(
            f"Full multi-agent mean F1 {_fmt(multi)} versus best single agent "
            f"`{best_name}` {_fmt(best_value)}. Removing the threat agent "
            f"(`multi_no_threat`) measured {_fmt(_mean(bundle, 'multi_no_threat', 'f1_macro'))}; "
            "this negative ablation result is reported as measured and should "
            "not be interpreted as the threat agent being useless outside this regime."
        )
        notes.append(
            "The hard regime was selected with one probe seed; it is exploratory "
            "and the 10 seeds are not a random sample of drift conditions."
        )
    if experiment == "exp08-centralized-vs-federated":
        notes.append(
            "Communication byte counters are zero because the study runs "
            "in-process without network envelopes. The result measures learning "
            "behaviour, not transport cost."
        )
    if experiment == "exp09-xai-fidelity-stability-overhead":
        exact = _mean(bundle, "local:exact_shapley", "elapsed_ms_mean")
        kernel = _mean(bundle, "local:kernel_shap", "elapsed_ms_mean")
        gradient = _mean(bundle, "local:integrated_gradients", "elapsed_ms_mean")
        notes.append(
            "Local mean elapsed time: exact Shapley "
            f"{_fmt(exact)} ms, KernelSHAP {_fmt(kernel)} ms, integrated "
            f"gradients {_fmt(gradient)} ms. Fidelity ratios are the module's "
            "own deletion measurements, not a universal ranking."
        )
        notes.append(
            "Exact Shapley is affordable only because these synthetic models "
            "have six features; production-width models would need sampling."
        )
    if experiment == "exp10-resource-constraints":
        for model_id in ("logreg-tfidf", "svm-tfidf"):
            default = _mean(bundle, f"{model_id}:default-threads", "throughput_rps")
            single = _mean(bundle, f"{model_id}:one-thread", "throughput_rps")
            if default and single:
                notes.append(
                    f"`{model_id}` throughput ratio (one thread / default): "
                    f"{_fmt(single / default, 3)}. This is a single-host, "
                    "in-process measurement."
                )
    if chart_names:
        notes.append(
            "Charts in this section: " + ", ".join(f"`{name}`" for name in chart_names) + "."
        )
    return notes


def _columns_for(bundle: dict[str, Any]) -> tuple[tuple[str, str, str], ...]:
    experiment = bundle.get("experiment_id")
    if experiment == "exp06-static-vs-adaptive":
        return (
            ("Pre-drift F1", "pre_drift_f1", "float"),
            ("Post-drift F1", "post_drift_f1", "float"),
            ("Recovery samples", "recovery_samples", "float"),
            ("Retrains", "retrain_count", "float"),
            ("Post batches", "post_promotion_batches", "float"),
        )
    if experiment == "exp08-centralized-vs-federated":
        return (
            ("Final F1", "f1_macro", "float"),
            ("Accuracy", "accuracy", "float"),
            ("Best accuracy", "best_accuracy", "float"),
            ("Convergence round", "convergence_round", "float"),
            ("Client failures", "client_failures", "float"),
            ("Wall seconds", "wall_seconds", "float"),
        )
    if experiment == "exp09-xai-fidelity-stability-overhead":
        return (
            ("Fidelity ratio (median)", "fidelity_ratio_median", "float"),
            ("Stability Spearman", "stability_spearman_mean", "float"),
            ("Stability Jaccard", "stability_jaccard_mean", "float"),
            ("Elapsed ms", "elapsed_ms_mean", "float"),
            ("Model evals", "model_evaluations_mean", "float"),
        )
    if experiment == "exp10-resource-constraints":
        return (
            ("P95 latency ms", "latency_p95_ms", "float"),
            ("Throughput rps", "throughput_rps", "float"),
            ("Peak memory bytes", "peak_memory_bytes", "int"),
            ("Artifact bytes", "artifact_bytes", "int"),
        )
    if experiment in {"exp04-behavioral-vs-nonbehavioral", "exp07-single-vs-multi-agent"}:
        return DEFAULT_COLUMNS + (
            ("Unknown rate", "unknown_rate", "float"),
            ("Review rate", "review_rate", "float"),
            ("Agent calls/case", "agent_invocations_per_case", "float"),
        )
    return DEFAULT_COLUMNS


def _values(
    bundle: dict[str, Any],
    system_ids: list[str],
    metric: str,
) -> tuple[list[float | None], list[float | None]]:
    values: list[float | None] = []
    errors: list[float | None] = []
    for system_id in system_ids:
        summary = _summary(bundle, system_id, metric)
        mean = _number(summary.get("mean"))
        values.append(mean)
        low = _number(summary.get("ci_low"))
        high = _number(summary.get("ci_high"))
        if mean is not None and low is not None and high is not None:
            errors.append(max(0.0, (high - low) / 2.0))
        else:
            errors.append(None)
    return values, errors


def _short_candidate(candidate: str) -> str:
    return (
        candidate.replace("individual:", "ind:")
        .replace("ablation:without_", "no-")
        .replace("single:", "single:")
        .replace("hybrid:", "hybrid:")
    )


def _average_curve(
    bundle: dict[str, Any],
    scenario: str,
    policy: str,
) -> tuple[list[float], list[float]]:
    grouped: dict[float, list[float]] = {}
    for trial in _accepted_trials(bundle):
        points = (
            (trial.get("meta") or {})
            .get("curves", {})
            .get(scenario, {})
            .get(policy, [])
        )
        for point in points:
            x_value = _number(point.get("start"))
            y_value = _number(point.get("f1_macro"))
            if x_value is None or y_value is None:
                continue
            grouped.setdefault(x_value, []).append(y_value)
    xs = sorted(grouped)
    return xs, [sum(grouped[x]) / len(grouped[x]) for x in xs]


def _build_charts(bundle: dict[str, Any], charts_dir: Path) -> list[str]:
    experiment = bundle.get("experiment_id", "experiment")
    written: list[str] = []
    systems = sorted(bundle.get("systems", {}))

    def add(name: str, svg: str) -> None:
        path = charts.write_svg(charts_dir / name, svg)
        written.append(path.name)

    if experiment == "exp01-rules-vs-ml":
        ids = [item for item in ("rule-keyword-tfidf", "logreg-tfidf", "svm-tfidf", "rf-metadata") if item in systems]
        values, errors = _values(bundle, ids, "f1_macro")
        add(
            "exp01-rules-vs-ml.svg",
            charts.grouped_bar_chart(
                title="Rules versus traditional ML: test macro-F1",
                description="Mean test macro-F1 across seeds with 95% t interval error bars.",
                categories=ids,
                series=[{"name": "Test macro-F1", "values": values, "errors": errors}],
                y_label="Macro-F1",
            ),
        )
    elif experiment == "exp02-traditional-vs-transformer":
        ids = [
            item
            for item in (
                "transformer:modernbert-base",
                "transformer:distilbert-base-uncased",
                "traditional:logreg-tfidf",
                "traditional:svm-tfidf",
                "traditional:rf-metadata",
                "rules:rule-keyword-tfidf",
            )
            if item in systems
        ]
        values, errors = _values(bundle, ids, "f1_macro")
        add(
            "exp02-frozen-transformer-vs-ml.svg",
            charts.grouped_bar_chart(
                title="Frozen transformer versus traditional ML: test macro-F1",
                description="Single frozen artifact; no seed-level confidence interval is available.",
                categories=ids,
                series=[{"name": "Test macro-F1", "values": values, "errors": errors}],
                y_label="Macro-F1",
            ),
        )
    elif experiment == "exp03-individual-vs-hybrid":
        individual_ids = [
            item
            for item in systems
            if item.endswith("@test")
            and (
                item.startswith("hybrid:")
                or item.startswith("individual:")
                or item == "single:transformer@test"
            )
        ]
        values, errors = _values(bundle, individual_ids, "f1_macro")
        add(
            "exp03-individual-vs-hybrid.svg",
            charts.grouped_bar_chart(
                title="Frozen hybrid versus individual detectors: test macro-F1",
                description="Single frozen artifact, grouped test split.",
                categories=[_short_candidate(item.replace("@test", "")) for item in individual_ids],
                series=[{"name": "Test macro-F1", "values": values, "errors": errors}],
                y_label="Macro-F1",
            ),
        )
        ablation_ids = [
            item
            for item in systems
            if item.endswith("@test") and item.startswith("ablation:")
        ]
        values, errors = _values(bundle, ablation_ids, "f1_macro")
        add(
            "exp03-ablations.svg",
            charts.grouped_bar_chart(
                title="Frozen leave-one-out ablations: test macro-F1",
                description="Hybrid full versus leave-one-out variants on one frozen test split.",
                categories=[_short_candidate(item.replace("@test", "")) for item in ablation_ids],
                series=[{"name": "Test macro-F1", "values": values, "errors": errors}],
                y_label="Macro-F1",
            ),
        )
    elif experiment == "exp04-behavioral-vs-nonbehavioral":
        ids = [item for item in ("behavior_only", "threat_only", "graph_only", "multi_all") if item in systems]
        values, errors = _values(bundle, ids, "f1_macro")
        add(
            "exp04-behavioral-vs-nonbehavioral.svg",
            charts.grouped_bar_chart(
                title="Behavioral versus non-behavioral agents: macro-F1",
                description="Mean binary macro-F1 over the hard synthetic regime with 95% t intervals.",
                categories=ids,
                series=[{"name": "Macro-F1", "values": values, "errors": errors}],
                y_label="Macro-F1",
            ),
        )
    elif experiment == "exp05-graph-vs-nongraph":
        ids = [
            item
            for item in ("graph:gcn-v1", "nongraph:non-graph-mlp-v1", "graph_statistical", "degree_heuristic")
            if item in systems
        ]
        values, errors = _values(bundle, ids, "f1_macro")
        add(
            "exp05-graph-vs-nongraph.svg",
            charts.grouped_bar_chart(
                title="Graph versus non-graph candidates: test macro-F1",
                description="Mean test macro-F1 across reduced graph seeds with 95% t intervals.",
                categories=ids,
                series=[{"name": "Test macro-F1", "values": values, "errors": errors}],
                y_label="Macro-F1",
            ),
        )
    elif experiment == "exp06-static-vs-adaptive":
        scenarios = ["concept_abrupt", "covariate_abrupt", "label_shift"]
        static_values, static_errors = _values(
            bundle, [f"static:{scenario}" for scenario in scenarios], "post_drift_f1"
        )
        adaptive_values, adaptive_errors = _values(
            bundle, [f"adaptive:{scenario}" for scenario in scenarios], "post_drift_f1"
        )
        add(
            "exp06-static-vs-adaptive.svg",
            charts.grouped_bar_chart(
                title="Static versus adaptive post-drift macro-F1",
                description="Mean post-drift macro-F1 with 95% t intervals; adaptive uses post-promotion F1 when available.",
                categories=scenarios,
                series=[
                    {"name": "Static", "values": static_values, "errors": static_errors},
                    {"name": "Adaptive", "values": adaptive_values, "errors": adaptive_errors, "color": charts.PALETTE[1]},
                ],
                y_label="Post-drift macro-F1",
            ),
        )
        xs, static_curve = _average_curve(bundle, "concept_abrupt", "static")
        adaptive_xs, adaptive_curve = _average_curve(bundle, "concept_abrupt", "adaptive")
        if len(xs) >= 2 and xs == adaptive_xs:
            add(
                "exp06-concept-drift-curve.svg",
                charts.line_chart(
                    title="Concept drift: mean macro-F1 by stream batch",
                    description="Seed-averaged batch macro-F1 for the concept-abrupt stream.",
                    x_values=xs,
                    series=[
                        {"name": "Static", "values": static_curve},
                        {"name": "Adaptive", "values": adaptive_curve, "color": charts.PALETTE[1]},
                    ],
                    x_label="Stream position (sample index)",
                    y_label="Batch macro-F1",
                ),
            )
    elif experiment == "exp07-single-vs-multi-agent":
        ids = [item for item in systems if item in {
            "threat_only", "behavior_only", "graph_only", "multi_all",
            "multi_no_graph", "multi_no_behavior", "multi_no_threat", "multi_stale_graph",
        }]
        values, errors = _values(bundle, ids, "f1_macro")
        add(
            "exp07-single-vs-multi-agent.svg",
            charts.grouped_bar_chart(
                title="Single agents, fusion and ablations: macro-F1",
                description="Mean binary macro-F1 over the exploratory hard regime with 95% t intervals.",
                categories=ids,
                series=[{"name": "Macro-F1", "values": values, "errors": errors}],
                y_label="Macro-F1",
            ),
        )
        ablation_ids = [
            item
            for item in ("multi_all", "multi_no_graph", "multi_no_behavior", "multi_no_threat", "multi_stale_graph")
            if item in systems
        ]
        values, errors = _values(bundle, ablation_ids, "f1_macro")
        add(
            "exp07-ablations.svg",
            charts.grouped_bar_chart(
                title="Leave-one-agent-out ablations: macro-F1",
                description="Mean binary macro-F1 with 95% t intervals.",
                categories=ablation_ids,
                series=[{"name": "Macro-F1", "values": values, "errors": errors}],
                y_label="Macro-F1",
            ),
        )
    elif experiment == "exp08-centralized-vs-federated":
        ids = [
            item
            for item in (
                "federated:centralized",
                "federated:federated_iid_4",
                "federated:federated_noniid_4_a0.3",
                "federated:federated_failure_8_rate0.1",
            )
            if item in systems
        ]
        values, errors = _values(bundle, ids, "f1_macro")
        add(
            "exp08-centralized-vs-federated.svg",
            charts.grouped_bar_chart(
                title="Centralized versus federated final macro-F1",
                description="Mean final macro-F1 with 95% t intervals.",
                categories=[item.replace("federated:", "") for item in ids],
                series=[{"name": "Final macro-F1", "values": values, "errors": errors}],
                y_label="Final macro-F1",
            ),
        )
    elif experiment == "exp09-xai-fidelity-stability-overhead":
        local_points = []
        for system_id in systems:
            if not system_id.startswith("local:"):
                continue
            local_points.append(
                {
                    "x": _mean(bundle, system_id, "elapsed_ms_mean"),
                    "y": _mean(bundle, system_id, "fidelity_ratio_median"),
                    "label": system_id.replace("local:", ""),
                }
            )
        global_points = []
        for system_id in systems:
            if not system_id.startswith("global:"):
                continue
            global_points.append(
                {
                    "x": _mean(bundle, system_id, "elapsed_ms_mean"),
                    "y": _mean(bundle, system_id, "fidelity_ratio_mean"),
                    "label": system_id.replace("global:", ""),
                }
            )
        if local_points or global_points:
            add(
                "exp09-xai-tradeoff.svg",
                charts.scatter_chart(
                    title="Explanation cost versus fidelity",
                    description="Mean elapsed milliseconds and fidelity ratio across synthetic model families.",
                    series=[
                        {"name": "Local methods", "points": local_points},
                        {"name": "Global methods", "points": global_points, "color": charts.PALETTE[1]},
                    ],
                    x_label="Mean elapsed ms",
                    y_label="Fidelity ratio",
                ),
            )
    elif experiment == "exp10-resource-constraints":
        ids = [f"{model_id}:{condition}" for model_id in ("logreg-tfidf", "svm-tfidf") for condition in ("default-threads", "one-thread")]
        ids = [item for item in ids if item in systems]
        latency_values, latency_errors = _values(bundle, ids, "latency_p95_ms")
        add(
            "exp10-latency.svg",
            charts.grouped_bar_chart(
                title="Inference p95 latency by thread condition",
                description="Mean p95 per-record latency with 95% t intervals.",
                categories=ids,
                series=[{"name": "p95 latency (ms)", "values": latency_values, "errors": latency_errors}],
                y_label="Milliseconds",
            ),
        )
        throughput_values, throughput_errors = _values(bundle, ids, "throughput_rps")
        add(
            "exp10-throughput.svg",
            charts.grouped_bar_chart(
                title="Inference throughput by thread condition",
                description="Mean per-record throughput with 95% t intervals.",
                categories=ids,
                series=[{"name": "Records/second", "values": throughput_values, "errors": throughput_errors}],
                y_label="Records per second",
            ),
        )
    return written


def _render_experiment_section(bundle: dict[str, Any], chart_names: list[str]) -> str:
    counts = _counts(bundle)
    lines = [
        f"## {bundle.get('title', bundle.get('experiment_id'))}",
        "",
        f"**Hypothesis.** {bundle.get('hypothesis', 'n/a')}",
        "",
        f"**Status.** {_status_line(bundle)}",
        "",
        "**Measured systems.**",
        "",
        _systems_table(bundle, _columns_for(bundle)),
        "",
        "**Paired comparisons.**",
        "",
        *_comparison_rows(bundle),
        "",
        "**Measured findings.**",
        "",
    ]
    findings = [_comparison_finding(item) for item in bundle.get("comparisons", [])]
    if not findings:
        findings = ["- No paired comparison was defined for this experiment."]
    lines.extend(findings)
    notes = _experiment_notes(bundle, chart_names)
    if notes:
        lines.extend(["", *[f"- {note}" for note in notes]])
    if counts["failed"] or counts["skipped"]:
        lines.extend(["", "**Trial failures and skips.**", ""])
        for trial in bundle.get("trials", []):
            if trial.get("status") in ACCEPTED_STATUSES:
                continue
            lines.append(
                f"- Seed {trial.get('seed')}: `{trial.get('status')}` - "
                f"{trial.get('error') or 'no error detail'}"
            )
    if bundle.get("limitations"):
        lines.extend(["", "**Limitations.**", ""])
        lines.extend(f"- {item}" for item in bundle["limitations"])
    lines.append("")
    return "\n".join(lines)


def render_results(
    bundles: list[dict[str, Any]],
    *,
    chart_map: dict[str, list[str]] | None = None,
) -> str:
    chart_map = chart_map or {}
    lines = [
        "# Phase 3 research evaluation - measured results",
        "",
        "All numbers in this file are generated from trial records written by the "
        "research-evaluation harness. Frozen studies are labelled; skipped or "
        "failed trials are not replaced with synthetic values.",
        "",
        "## Overall status",
        "",
        "| # | Experiment | Accepted / requested | Primary comparison | Δ (95% CI) | p | Reading |",
        "|---:|---|---:|---|---:|---:|---|",
    ]
    for bundle in bundles:
        counts = _counts(bundle)
        primary = (bundle.get("comparisons") or [{}])[0]
        difference = _number(primary.get("difference"))
        low = _number(primary.get("ci_low"))
        high = _number(primary.get("ci_high"))
        interval = (
            f"{_fmt(low, 4)} to {_fmt(high, 4)}"
            if low is not None and high is not None
            else "n/a"
        )
        p_value = primary.get("paired_t_p", primary.get("p_value"))
        lines.append(
            f"| {bundle.get('order', '-')} | {bundle.get('title', bundle.get('experiment_id'))} "
            f"| {counts['accepted']}/{len(bundle.get('seeds', []))} "
            f"| {primary.get('label', 'descriptive only')} "
            f"| {_fmt(difference, 4)} | {_p(p_value)} "
            f"| {primary.get('significance', 'descriptive')} |"
        )
    lines.extend(["", "## Experiment details", ""])
    for bundle in bundles:
        lines.append(_render_experiment_section(bundle, chart_map.get(bundle["experiment_id"], [])))
    lines.extend(
        [
            "## Statistical reading guide",
            "",
            "- Seed-level comparisons use a two-sided paired t interval over seeds. "
            "Wilcoxon signed-rank is reported as a secondary check.",
            "- With five paired seeds, an exact two-sided Wilcoxon test cannot "
            "reach p<0.05. A non-significant result is not evidence of equivalence.",
            "- Frozen studies use paired record bootstrap and exact McNemar. These "
            "are descriptive because the artifact represents one training seed.",
            "- Multiple seed-level comparisons within an experiment receive a Holm "
            "adjustment; the unadjusted paired t p-value remains the primary row.",
            "",
        ]
    )
    return "\n".join(lines)


def render_protocol(bundles: list[dict[str, Any]], settings: ResearchSettings) -> str:
    lines = [
        "# Research evaluation protocol (v1)",
        "",
        "This protocol was fixed before the full run. It reuses the existing "
        "Phase 3 experiment modules under a shared measurement and reporting "
        "layer. The harness does not modify detectors, weights, policies or "
        "authorization behaviour.",
        "",
        "## Data and isolation",
        "",
        "- Evaluation is synthetic-only. No approved external public dataset was "
        "supplied, so no external claim is made.",
        "- Baseline-family studies use the project's 72-record synthetic "
        "template corpus with grouped, leakage-checked train/validation/test "
        "splits. The frozen transformer and hybrid studies use seed 42.",
        "- Test isolation: the baseline runner writes a selection lock after "
        "validation selection and calibration, then scores the test split. The "
        "harness never feeds test metrics back into selection.",
        "- The graph, adaptive, multi-agent, federated and XAI studies generate "
        "their own seeded synthetic data and use their module's documented "
        "selection or no-selection procedure.",
        "",
        "## Seeds",
        "",
        "| Experiment | Seeds | Rationale |",
        "|---|---|---|",
    ]
    for bundle in bundles:
        seeds = ", ".join(str(seed) for seed in bundle.get("seeds", []))
        lines.append(
            f"| {bundle.get('title', bundle.get('experiment_id'))} | {seeds} | "
            f"{bundle.get('protocol', {}).get('seed_rationale', 'Pre-registered repeated trials.')} |"
        )
    lines.extend(
        [
            "",
            "Repeated-trial counts: five seeds for the expensive baseline, graph "
            "and adaptive studies; ten seeds for the cheaper multi-agent, "
            "federated and XAI studies; three seeds for the resource study. "
            "Frozen studies use the committed artifact's seed and are not "
            "presented as repeated training runs.",
            "",
            "## Shared metrics",
            "",
            "- Classification: accuracy, macro precision, macro recall, macro-F1, "
            "weighted-F1, macro FPR, macro FNR, PR-AUC, ROC-AUC, log loss and "
            "top-label/classwise ECE where probabilities exist.",
            "- Selective behaviour: UNKNOWN rate, prediction coverage, selective "
            "accuracy and selective macro-F1 where the module emits UNKNOWN.",
            "- Cost: measured per-record and batch latency, throughput, `tracemalloc` "
            "peak allocation, artifact bytes, wall time and agent calls per case.",
            "- Drift: detector delay in samples, false-alarm episodes, retrain "
            "count, pre-drift and post-drift macro-F1 and recovery samples when "
            "the module reports a finite value.",
            "- Explanations: fidelity ratio, background and perturbation stability, "
            "top-k Jaccard, comprehensiveness, sufficiency, elapsed milliseconds "
            "and model evaluations.",
            "",
            "## Statistical analysis",
            "",
            "- Seed-level: two-sided paired t test and t-based 95% interval on the "
            "per-seed metric difference; Wilcoxon signed-rank as a secondary test; "
            "Cohen's dz as an effect size.",
            "- Frozen splits: paired record bootstrap (2,000 resamples) for the "
            "macro-F1 difference and exact McNemar for paired correctness. These "
            "are descriptive, not a substitute for independent seeds.",
        "- Multiplicity: Holm step-down adjustment is applied within each "
        "experiment's seed-level comparison family and within each frozen "
        "record-level split family. Exact McNemar p-values are also reported "
        "but are not multiplicity-adjusted.",
            "- Negative and inconclusive results are reported with the same "
            "prominence as positive results.",
            "",
            "## Reduced configurations",
            "",
            "| Study | Reduced choice | Reason |",
            "|---|---|---|",
            "| Experiment 5 graph | 4 train / 2 validation / 4 test organizations, "
            "1 snapshot, 8 epochs, patience 4, GCN width 32 | Keep five seeds "
            "affordable while preserving organization-held-out splits |",
            "| Experiment 6 adaptive | 1,800 samples, 500 reference, 300 bootstrap, "
            "batch 100, 300 minimum post-drift, 200 retrain evaluation, 150 epochs "
            "| Keep five seeds affordable; module minima respected |",
            "| Experiment 7 multi-agent | signal 0.55, noise 1.1, 200 cases | "
            "Avoid the saturated default regime; chosen with one probe seed and "
            "therefore exploratory |",
            "| Experiment 9 XAI | 6 features, 16 background, 8 instances, 64 "
            "KernelSHAP samples, 8 IG steps | Keep ten seeds affordable; exact "
            "Shapley remains enumerable |",
            "| Experiment 10 resource | 8 repeated passes, 2 text models, 3 seeds | "
            "Measure the thread-count effect without a long benchmark |",
            "",
            "## Frozen artifacts",
            "",
            "| Artifact | Role | Policy |",
            "|---|---|---|",
            "| `baseline-v1-20261201T031226Z-27ad1293` | Traditional ML reference "
            "for Experiments 1-2 | Committed predictions and metrics; not retrained "
            "for the frozen comparison |",
            "| `transformer-v1-20261201T152139Z-aaafd37b` | Transformer comparison "
            "for Experiment 2 | Committed predictions and metrics; `transformers` "
            "is not installed, so no fresh transformer run is claimed |",
            "| `hybrid-v1-20261201T154500Z-measured` | Individual/hybrid comparison "
            "for Experiment 3 | Committed validation and test predictions for all "
            "candidates |",
            "",
            "## Deviations and researcher degrees of freedom",
            "",
            "- Experiment 7's hard regime was selected after one probe seed. The "
            "selection is recorded, and the result is labelled exploratory.",
            "- Experiment 4 uses the multi-agent behavior agent because the "
            "`ml_engine/behavioral_analysis` implementation files are empty.",
            "- The transformer and hybrid studies cannot be retrained in this "
            "environment; their results are frozen evidence.",
            "- The federated study is an in-process simulation; communication byte "
            "counters are measured as zero rather than modeled.",
            "",
            "## Reproduction",
            "",
            "```powershell",
            "$env:PYTHONPATH=\"D:\\SentinelAI-X\"",
            "python -m ml_engine.research_evaluation --resume",
            "python -m ml_engine.research_evaluation --experiments 1,7 --quick",
            "python -m ml_engine.research_evaluation --report-only",
            "```",
            "",
            f"Output directory: `{settings.output_dir}`.",
            "",
        ]
    )
    return "\n".join(lines)


def render_findings(bundles: list[dict[str, Any]]) -> str:
    lines = [
        "# Measured findings",
        "",
        "Each bullet is a direct reading of the generated comparison records. "
        "No finding is a production security claim, and no citation or external "
        "baseline is implied.",
        "",
        "## Confirmed measurements",
        "",
    ]
    any_confirmed = False
    for bundle in bundles:
        findings = [
            _comparison_finding(item)
            for item in bundle.get("comparisons", [])
            if item.get("significance") == "significant"
        ]
        if findings:
            any_confirmed = True
            lines.extend([f"### {bundle.get('title')}", "", *findings, ""])
    if not any_confirmed:
        lines.extend(
            [
                "No seed-level comparison met the pre-registered alpha=0.05 "
                "criterion. This is a measured outcome, not a reason to change "
                "the test or drop experiments.",
                "",
            ]
        )
    lines.extend(["## Negative, null and inconclusive results", ""])
    for bundle in bundles:
        findings = [
            _comparison_finding(item)
            for item in bundle.get("comparisons", [])
            if item.get("significance") != "significant"
        ]
        if findings:
            lines.extend([f"### {bundle.get('title')}", "", *findings, ""])
    lines.extend(
        [
            "## What the evaluation does not establish",
            "",
            "- It does not establish real-world detection performance: all data "
            "and models are synthetic or project-authored.",
            "- It does not establish causal effects of architecture, graph "
            "structure or collaboration; those are measured associations under "
            "one protocol.",
            "- It does not establish that any explanation is useful to a human "
            "reviewer or causally faithful beyond the deletion/perturbation "
            "measurements used here.",
            "- It does not establish production latency, throughput or memory: "
            "measurements are in-process on one host.",
            "- It does not authorize, deny or change any permission. Every signal "
            "remains advisory.",
            "",
        ]
    )
    return "\n".join(lines)


def render_limitations(bundles: list[dict[str, Any]]) -> str:
    lines = [
        "# Limitations",
        "",
        "## Shared",
        "",
        "- Synthetic data only. No approved external dataset was available, so "
        "no external validity claim is made.",
        "- The baseline-family test split has 12 records; intervals are wide and "
        "one changed prediction moves accuracy by about 0.083.",
        "- The synthetic corpus is balanced by construction; deployment "
        "prevalence, adversarial drift and label noise are not represented.",
        "- Latency and memory are in-process, single-host measurements. They "
        "exclude network, queueing, batching under load and concurrent tenants.",
        "- Five paired seeds give low power. Exact Wilcoxon cannot reach p<0.05 "
        "with five pairs; t intervals and effect sizes are reported alongside.",
        "- Multiple comparisons are exploratory. Holm adjustment is reported, "
        "but the evaluation was not a confirmatory clinical-style trial.",
        "",
        "## Per experiment",
        "",
    ]
    for bundle in bundles:
        lines.append(f"### {bundle.get('title', bundle.get('experiment_id'))}")
        lines.append("")
        for item in bundle.get("limitations", []) or ["No additional limitation recorded."]:
            lines.append(f"- {item}")
        lines.append("")
    lines.extend(
        [
            "## Explicitly unavailable capabilities",
            "",
            "- `transformers` is not installed, so transformer training and "
            "inference were not rerun.",
            "- `ml_engine/behavioral_analysis` contains no implementation modules, "
            "so Experiment 4 uses the multi-agent behavior agent as a proxy.",
            "- `shap`, `matplotlib`, `pandas`, `statsmodels`, `optuna` and `mlflow` "
            "are not installed. The harness uses the module implementations, "
            "pure-Python statistics and pure-SVG charts.",
            "- No human evaluation of explanations was performed.",
            "",
        ]
    )
    return "\n".join(lines)


def render_readme(
    bundles: list[dict[str, Any]],
    settings: ResearchSettings,
    chart_map: dict[str, list[str]],
) -> str:
    accepted = sum(_counts(bundle)["accepted"] for bundle in bundles)
    requested = sum(len(bundle.get("seeds", [])) for bundle in bundles)
    lines = [
        "# Phase 3 research evaluation evidence bundle",
        "",
        "This directory is generated by `ml_engine.research_evaluation`. It "
        "contains the protocol, measured trial records, aggregate result tables, "
        "comparisons, findings, limitations, pure-SVG charts and a manifest.",
        "",
        f"- Accepted trials: {accepted} / {requested} requested.",
        f"- Experiments: {len(bundles)}.",
        f"- Output: `{settings.output_dir}`.",
        "",
        "## Files",
        "",
        "- `protocol.md` - pre-registered choices, seeds, metrics, reduced "
        "configurations and deviations.",
        "- `results.md` - measured systems, comparisons and per-experiment notes.",
        "- `findings.md` - confirmed, negative and inconclusive readings.",
        "- `limitations.md` - shared and per-experiment limitations.",
        "- `results.json` - machine-readable bundles (trials, aggregates, comparisons).",
        "- `manifest.json` - environment, git state, seeds and file hashes.",
        "- `charts/` - dependency-free SVG charts.",
        "- `runs/` - one JSON record per experiment and seed.",
        "",
        "## Status",
        "",
        "| # | Experiment | Accepted / requested | Charts |",
        "|---:|---|---:|---|",
    ]
    for bundle in bundles:
        names = chart_map.get(bundle["experiment_id"], [])
        lines.append(
            f"| {bundle.get('order', '-')} | {bundle.get('title', bundle.get('experiment_id'))} "
            f"| {_counts(bundle)['accepted']}/{len(bundle.get('seeds', []))} "
            f"| {', '.join(f'`{name}`' for name in names) or 'n/a'} |"
        )
    lines.extend(
        [
            "",
            "## Reproduce",
            "",
            "```powershell",
            "$env:PYTHONPATH=\"D:\\SentinelAI-X\"",
            "python -m ml_engine.research_evaluation --resume",
            "python -m ml_engine.research_evaluation --experiments 1,7 --quick",
            "python -m ml_engine.research_evaluation --report-only",
            "```",
            "",
            "Use `--seeds 101,102` to override the seed list for a smoke run. "
            "Do not compare a quick run's numbers with the full protocol.",
            "",
            "## Boundary",
            "",
            "Every result is advisory. No experiment grants, denies or changes a "
            "permission, and no result is a production security benchmark.",
            "",
        ]
    )
    return "\n".join(lines)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            digest.update(block)
    return "sha256:" + digest.hexdigest()


def _package_version(name: str) -> str | None:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def _git_state() -> dict[str, Any]:
    def run(*args: str) -> str | None:
        try:
            completed = subprocess.run(
                ["git", *args],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        return completed.stdout.strip() if completed.returncode == 0 else None

    status = run("status", "--porcelain")
    return {
        "commit": run("rev-parse", "HEAD"),
        "branch": run("rev-parse", "--abbrev-ref", "HEAD"),
        "dirty": bool(status),
    }


def _environment() -> dict[str, Any]:
    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "packages": {
            name: _package_version(name)
            for name in (
                "numpy",
                "scipy",
                "scikit-learn",
                "torch",
                "networkx",
                "psutil",
                "threadpoolctl",
            )
        },
    }


def _write_text(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _write_json(path: Path, payload: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(json_safe(payload), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return path


def generate_reports(
    bundles: list[dict[str, Any]],
    settings: ResearchSettings,
    *,
    started_at: datetime,
    duration_seconds: float,
) -> dict[str, Any]:
    """Write the complete evidence bundle and return the manifest."""
    output_dir = settings.output_dir
    charts_dir = output_dir / "charts"
    output_dir.mkdir(parents=True, exist_ok=True)
    charts_dir.mkdir(parents=True, exist_ok=True)
    chart_map: dict[str, list[str]] = {}
    for bundle in bundles:
        chart_map[bundle["experiment_id"]] = _build_charts(bundle, charts_dir)

    files: list[Path] = []
    files.append(_write_text(output_dir / "protocol.md", render_protocol(bundles, settings)))
    files.append(_write_text(output_dir / "results.md", render_results(bundles, chart_map=chart_map)))
    files.append(_write_text(output_dir / "findings.md", render_findings(bundles)))
    files.append(_write_text(output_dir / "limitations.md", render_limitations(bundles)))
    files.append(_write_text(output_dir / "README.md", render_readme(bundles, settings, chart_map)))
    files.append(_write_json(output_dir / "results.json", {"bundles": bundles}))
    files.extend(sorted(charts_dir.glob("*.svg")))

    manifest: dict[str, Any] = {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(UTC).isoformat(),
        "started_at": started_at.isoformat(),
        "duration_seconds": duration_seconds,
        "output_dir": str(output_dir),
        "workdir": str(settings.workdir),
        "quick": settings.quick,
        "bootstrap_resamples": settings.bootstrap_resamples,
        "environment": _environment(),
        "git": _git_state(),
        "experiments": [
            {
                "experiment_id": bundle["experiment_id"],
                "title": bundle.get("title"),
                "order": bundle.get("order"),
                "seeds": bundle.get("seeds", []),
                "counts": _counts(bundle),
                "duration_seconds": bundle.get("duration_seconds"),
                "protocol": bundle.get("protocol"),
                "comparisons": len(bundle.get("comparisons", [])),
            }
            for bundle in bundles
        ],
        "files": [],
        "notes": [
            "All results are advisory and synthetic-data-based unless a frozen "
            "artifact is explicitly identified.",
            "Manifest hashes cover every generated file except manifest.json itself.",
        ],
    }
    for path in sorted(output_dir.rglob("*")):
        if path.is_file() and path.name != "manifest.json":
            manifest["files"].append(
                {
                    "path": path.relative_to(output_dir).as_posix(),
                    "bytes": path.stat().st_size,
                    "sha256": _sha256(path),
                }
            )
    _write_json(output_dir / "manifest.json", manifest)
    return manifest
