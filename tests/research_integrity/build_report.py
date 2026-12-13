"""Render the research reproducibility assessment + integrity report.

Output: ``docs/developer/research-integrity-report.md`` — per-area
checklist (27 validation areas), findings table, and honest limitations.
Discrepancies are flagged for human academic review; nothing is declared
fraudulent automatically.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tests.research_integrity.checks import run_checks, summarize  # noqa: E402

OUT = ROOT / "docs" / "developer" / "research-integrity-report.md"

AREAS = {
    1: "Dataset provenance", 2: "Dataset licensing metadata",
    3: "Dataset version references", 4: "Dataset checksums",
    5: "Dataset partition documentation", 6: "Random seed configuration",
    7: "Model version references", 8: "Training configurations",
    9: "Hyperparameter records", 10: "Hardware specifications",
    11: "Software dependency versions", 12: "Experiment identifiers",
    13: "Evaluation metric calculations", 14: "Baseline comparison consistency",
    15: "Ablation study configurations", 16: "Statistical analysis inputs",
    17: "Confidence interval calculations", 18: "Research result tables",
    19: "Research visualization source data", 20: "Benchmark metadata",
    21: "Model artifact references", 22: "Citation metadata",
    23: "Bibliography consistency", 24: "LaTeX compilation",
    25: "Reproducibility instructions", 26: "AI assistance disclosure",
    27: "Author contribution documentation",
}

# areas not fully automatable — always require human sign-off
MANUAL_AREAS = {10, 14, 18, 26, 27}


def render(generated: str) -> str:
    findings = run_checks()
    counts = summarize(findings)
    lines = [
        "# Research reproducibility & academic integrity report",
        "",
        f"Generated: {generated}",
        "",
        "Framework: `tests/research_integrity/` — static inspection of",
        "DeepSeek (ml_engine experiments + research_evaluation), Qwen",
        "(knowledge_security/research) and Cline (digital_twin",
        "research_eval) artifacts. **Discrepancies are flagged for human",
        "academic review — incomplete metadata is not a fraud finding.**",
        "",
        "## Summary",
        "",
        "| Status | Count |",
        "|---|---|",
    ]
    lines += [f"| {k} | {v} |" for k, v in counts.items()]
    lines += [
        "",
        "## Validation-area checklist",
        "",
        "| # | Area | Best observed status | Note |",
        "|---|---|---|---|",
    ]
    rank = {"fail": 4, "warn": 3, "manual_review": 2, "pass": 1, "not_run": 0}
    for area in sorted(AREAS):
        rel = [f for f in findings if f.area == area]
        if not rel:
            status, note = "not_run", "no check mapped"
        else:
            worst = max(rel, key=lambda f: rank.get(f.status, 0))
            status = worst.status
            note = "requires human review" if area in MANUAL_AREAS else worst.detail[:80]
        lines.append(f"| {area} | {AREAS[area]} | **{status}** | {note} |")
    lines += [
        "",
        "## Findings (warn/fail/manual_review/not_run)",
        "",
        "| Check | Area | Subject | Status | Detail |",
        "|---|---|---|---|---|",
    ]
    attention = [f for f in findings if f.status != "pass"]
    if not attention:
        lines.append("| — | — | — | — | no discrepancies found |")
    for f in attention:
        lines.append(f"| `{f.check}` | {f.area} | `{f.subject}` | "
                     f"**{f.status}** | {f.detail} |")
    lines += [
        "",
        "## Limitations",
        "",
        "- Static metadata inspection only — no experiment was re-executed;",
        "  reproducibility is assessed from recorded artifacts, not reruns.",
        "- Metric-range checks cover parseable tables/JSON; prose claims in",
        "  manuscripts require human cross-check against result files.",
        "- LaTeX compilation, GPU benchmarks and Phase-8 integrated-system",
        "  experiments are explicitly NOT_RUN / pending integration.",
        "- Peer review, publication status and research novelty are NOT",
        "  claimed anywhere in this report.",
        "- This is an integrity *checklist*, not a certification.",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    generated = datetime.now(UTC).isoformat(timespec="seconds")
    OUT.write_text(render(generated), encoding="utf-8")
    counts = summarize(run_checks())
    print(f"wrote {OUT}")
    print(counts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
