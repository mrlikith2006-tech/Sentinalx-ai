"""Research-evaluation runner: executes the 15-experiment registry and
exports verified results for Qwen's manuscript/statistical analysis.

Honesty contract:
- Only metrics produced by actually-executed code are exported.
- ``-1.0`` sentinels mark "not measured / not available" (e.g. GPU, p99).
- ``kind`` labels every experiment component|mock|integration_deferred.
- No significance tests are fabricated; raw per-experiment metrics only.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from digital_twin.research_eval.experiments import EXPERIMENTS, ExperimentSpec

DISCLAIMER = (
    "Phase 5 digital-twin research evaluation. Synthetic/fictional data and "
    "mock or component-level dependencies only. NOT verified production "
    "security, NOT statistically validated conclusions. Mock-kind "
    "experiments measure heuristic behavior, not deployed detectors. "
    "Integration-dependent claims deferred to Phase 8 (Claude Code)."
)


@dataclass
class ExperimentResult:
    id: str
    title: str
    kind: str
    trials: int
    duration_seconds: float
    metrics: dict[str, float]
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "title": self.title, "kind": self.kind,
                "trials": self.trials,
                "duration_seconds": round(self.duration_seconds, 3),
                "metrics": self.metrics, "error": self.error}


def run_experiment(spec: ExperimentSpec, *,
                   trials: int | None = None) -> ExperimentResult:
    t = trials if trials is not None else spec.default_trials
    start = time.perf_counter()
    try:
        metrics = spec.run(t)
        err = None
    except Exception as exc:
        metrics = {}
        err = f"{type(exc).__name__}: {exc}"
    return ExperimentResult(
        id=spec.id, title=spec.title, kind=spec.kind, trials=t,
        duration_seconds=time.perf_counter() - start,
        metrics={k: (float(v) if isinstance(v, (int, float)) else v)
                 for k, v in metrics.items()},
        error=err)


def run_all(*, trials: int | None = None) -> list[ExperimentResult]:
    return [run_experiment(s, trials=trials) for s in EXPERIMENTS]


def export(results: list[ExperimentResult], out_dir: str | Path) -> dict[str, Path]:
    """Write results.json + RESULTS.md for Qwen's analysis pipeline."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_at": datetime.now(UTC).isoformat(),
        "suite": "sentinelai-x-phase5-research-eval",
        "disclaimer": DISCLAIMER,
        "experiments": [r.to_dict() for r in results],
        "kind_counts": {
            k: sum(1 for r in results if r.kind == k)
            for k in ("component", "mock", "integration_deferred")},
        "errors": [r.id for r in results if r.error],
    }
    json_path = out / "phase5_research_results.json"
    json_path.write_text(json.dumps(payload, indent=2, default=str) + "\n",
                         encoding="utf-8")

    lines = [
        "# Phase 5 Digital-Twin Research Evaluation — Results",
        "",
        f"Generated: {payload['generated_at']}",
        "",
        f"> {DISCLAIMER}",
        "",
        "| ID | Experiment | Kind | Trials | Duration(s) | Error |",
        "|---|---|---|---|---|---|",
    ]
    for r in results:
        lines.append(f"| {r.id} | {r.title} | {r.kind} | {r.trials} | "
                     f"{r.duration_seconds:.1f} | {r.error or '-'} |")
    lines += ["", "## Metrics", ""]
    for r in results:
        lines.append(f"### {r.id} — {r.title} ({r.kind})")
        if r.error:
            lines.append(f"- ERROR: `{r.error}`")
        for k, v in sorted(r.metrics.items()):
            lines.append(f"- `{k}` = {v}")
        lines.append("")
    md_path = out / "RESULTS.md"
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return {"json": json_path, "markdown": md_path}
