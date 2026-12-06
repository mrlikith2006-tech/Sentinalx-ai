"""Structured policy simulation reports for the digital twin.

Aggregates `PolicySimulationResult`s and comparison outputs into a
versioned, reproducible report. Simulation results are NOT verified
production security — the report says so explicitly.
"""
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any

from pydantic import BaseModel, ConfigDict

from .policy_validator import PolicySimulationResult


class PolicyRecommendation(BaseModel):
    model_config = ConfigDict(frozen=True)
    direction: str
    requires_human_review: bool = True
    auto_apply: bool = False
    rationale: str = ""
    flip_count: int = 0


class PolicySimulationReport(BaseModel):
    model_config = ConfigDict(frozen=True)
    report_id: str
    generated_at: str
    seed: int
    simulations: tuple[PolicySimulationResult, ...]
    comparisons: tuple[dict[str, Any], ...] = ()
    summary: dict[str, Any]
    reproducibility_hash: str
    disclaimer: str = (
        "Policy simulation effectiveness on synthetic fixtures only. "
        "NOT verified production security. Recommendations require human "
        "review and never auto-apply.")


def build_report(seed: int,
                 simulations: list[PolicySimulationResult],
                 comparisons: list[dict[str, Any]] | None = None) -> PolicySimulationReport:
    """Assemble a reproducible report from simulation results."""
    sims = tuple(simulations)
    comps = tuple(comparisons or [])
    summary = {
        "total_simulations": len(sims),
        "mean_decision_accuracy": round(
            sum(s.decision_accuracy for s in sims) / max(len(sims), 1), 4),
        "total_requests": sum(s.total_requests for s in sims),
        "total_correct": sum(s.correct_decisions for s in sims),
        "mean_false_denial_rate": round(
            sum(s.false_denial_rate for s in sims) / max(len(sims), 1), 4),
        "total_conflicts": sum(len(s.policy_conflicts) for s in sims),
        "comparisons": len(comps),
    }
    blob = "|".join(
        f"{s.config_version_id}:{s.correct_decisions}/{s.total_requests}"
        for s in sims) + f"|seed={seed}"
    return PolicySimulationReport(
        report_id=f"policy-sim-{seed}",
        generated_at=datetime.now(UTC).isoformat(),
        seed=seed,
        simulations=sims,
        comparisons=comps,
        summary=summary,
        reproducibility_hash=sha256(blob.encode()).hexdigest()[:16])
