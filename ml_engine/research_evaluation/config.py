"""Shared configuration for the research-evaluation harness."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class ResearchSettings:
    """Runtime settings shared by every experiment adapter."""

    output_dir: Path = Path("ml_engine/docs/reports/research_eval_v1")
    workdir: Path = Path("ml_engine/experiments/research_eval_work")
    frozen_root: Path = Path("ml_engine/experiments")
    quick: bool = False
    bootstrap_resamples: int = 2_000
    seed_override: tuple[int, ...] | None = None
    chart_width: int = 920
    chart_height: int = 500
    extra: dict[str, object] = field(default_factory=dict)

    def trial_workdir(self, experiment_id: str, seed: int) -> Path:
        """Return an isolated, writable directory for one trial."""
        path = self.workdir / experiment_id / f"seed-{seed}"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def resolved_seeds(self, default: tuple[int, ...], quick: tuple[int, ...]) -> tuple[int, ...]:
        """Apply a CLI seed override, otherwise use the experiment default."""
        if self.seed_override is not None:
            return self.seed_override
        return quick if self.quick else default
