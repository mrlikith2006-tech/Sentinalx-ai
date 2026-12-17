"""Reproducible analysis: ingest results/*.json -> stats tables + SVG figures.

Run: python -m knowledge_security.research.statistical_analysis.run_analysis
Writes research/results/analysis_tables_v1.json and research/figures/*.svg.
"""
import json
import platform
from pathlib import Path

from .stats import (
    bar_chart,
    scatter_ci,
    wilson_ci,
)

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
FIGURES = ROOT / "figures"


def _load(name):
    p = RESULTS / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def main():
    FIGURES.mkdir(exist_ok=True)
    tables = {"analysis": "phase4_v1", "python": platform.python_version(),
              "caveat": "pilot-scale synthetic fixtures; CIs are Wilson/bootstrap "
                        "on small n — interpret as uncertainty, not proof"}

    # --- PII detection: precision/recall/F1 with Wilson CIs ---
    pii = _load("pii_synthetic_v1.json")
    if pii:
        m = pii.get("metrics", {})
        # reconstruct TP/FP/FN if present in cases summary
        tp = m.get("tp"); fp = m.get("fp"); fn = m.get("fn")
        if tp is not None and fp is not None and fn is not None:
            n_pos, n_neg = tp + fn, fp + (m.get("tn") or 0)
            tables["pii_detection"] = {
                "precision": m.get("precision"), "recall": m.get("recall"),
                "f1": m.get("f1"), "fnr": m.get("false_negative_rate"),
                "precision_ci95": wilson_ci(tp, tp + fp),
                "recall_ci95": wilson_ci(tp, tp + fn),
                "n_positive": n_pos, "n_negative": n_neg,
                "note": "Wilson CIs; small-n caveat applies"}
        else:
            tables["pii_detection"] = {"metrics": m,
                                       "note": "raw counts absent; descriptive only"}

    # --- Citation verification ---
    cit = _load("citation_synthetic_v1.json")
    if cit:
        m = cit.get("metrics", {})
        ud = m.get("unsupported_detection", {})
        tables["citation_verification"] = {
            "state_accuracy": m.get("state_accuracy"),
            "citation_precision_est": m.get("citation_precision_estimated"),
            "citation_recall_est": m.get("citation_recall_estimated"),
            "unsupported_detection": ud,
            "unsupported_recall_ci95": wilson_ci(ud.get("tp", 0),
                                                 ud.get("tp", 0) + ud.get("fn", 0))
            if ud else None,
            "n_cases": m.get("cases"),
            "latency_ms": {"p50": m.get("latency_ms_p50"),
                           "p95": m.get("latency_ms_p95")}}

    # --- Redaction policies ---
    red = _load("redaction_synthetic_v1.json")
    if red:
        tables["redaction"] = {"policies": red.get("policies", []),
                               "note": "per-policy leak/residual/utility/latency"}

    # --- Benchmark experiments ---
    bench = _load("benchmark_v1.json")
    if bench:
        exps = bench.get("experiments", {})
        tables["benchmark_experiments"] = {
            k: {kk: vv for kk, vv in v.items() if kk != "note"}
            for k, v in exps.items()}
        # E6 paired comparison -> McNemar on discordant fixture outcomes
        e6 = exps.get("exp6_rule_vs_context_aware", {})
        if "context_aware_detector" in e6:
            # discordant counts approximated from metrics on 7 fixtures
            tables["e6_paired_note"] = (
                "McNemar requires per-fixture paired outcomes; current artifact "
                "stores aggregates only — paired test pending raw rows")

    # --- Figures ---
    if pii and pii.get("metrics"):
        m = pii["metrics"]
        bar_chart(["precision", "recall", "f1"],
                  [m.get("precision", 0), m.get("recall", 0), m.get("f1", 0)],
                  "PII detection — pilot metrics", "score",
                  FIGURES / "pii_detection_metrics.svg")
    if red and red.get("policies"):
        labels, leaks, residuals, ratios = [], [], [], []
        for p in red["policies"]:
            labels.append(p.get("policy", "?"))
            leaks.append(p.get("verbatim_leak_rate") or 0)
            residuals.append(p.get("residual_detection_rate") or 0)
            ratios.append(p.get("mean_length_ratio") or 0)
        bar_chart(labels, leaks, "Verbatim leak rate by redaction policy",
                  "rate", FIGURES / "redaction_leak_rates.svg")
        bar_chart(labels, residuals, "Residual detection rate by policy",
                  "rate", FIGURES / "redaction_residual_rates.svg")
        bar_chart(labels, ratios, "Utility preservation (length ratio)",
                  "ratio", FIGURES / "redaction_utility.svg")
    if bench:
        exps = bench.get("experiments", {})
        e12 = exps.get("exp12_overhead", {})
        if e12:
            bar_chart(["unguarded", "detect", "detect+redact"],
                      [e12.get("unguarded_p95_ms", 0), e12.get("detect_p95_ms", 0),
                       e12.get("redact_p95_ms", 0)],
                      "Component latency p95 (ms)", "ms",
                      FIGURES / "overhead_latency.svg")
        # authorized vs prevented rates (E4/E11)
        e4 = exps.get("exp4_access_restrictions", {})
        if e4:
            scatter_ci(["INTERNAL ceiling", "RESTRICTED ceiling"],
                       [e4.get("authorized_completion_internal", 0),
                        e4.get("authorized_completion_restricted", 0)],
                       [(None, None), (None, None)],
                       "Authorized retrieval completion rate",
                       "rate", FIGURES / "access_completion.svg")

    out = RESULTS / "analysis_tables_v1.json"
    out.write_text(json.dumps(tables, indent=2, default=str) + "\n",
                   encoding="utf-8")
    figs = sorted(p.name for p in FIGURES.glob("*.svg"))
    print(json.dumps({"tables": str(out), "figures": figs}, indent=1))


if __name__ == "__main__":
    main()
