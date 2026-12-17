"""Run and report the Phase 3 machine-learning research evaluation."""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ml_engine.research_evaluation.adapters import build_specs
from ml_engine.research_evaluation.common import (
    ExperimentSkipped,
    aggregate_systems,
    json_safe,
    seed_comparison,
)
from ml_engine.research_evaluation.config import ResearchSettings
from ml_engine.research_evaluation.reporting import generate_reports
from ml_engine.research_evaluation.stats import holm


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(json_safe(payload), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _selected_specs(experiment_filter: str | None):
    specs = build_specs()
    if not experiment_filter:
        return specs
    try:
        selected = {int(value.strip()) for value in experiment_filter.split(",")}
    except ValueError as exc:
        raise ValueError("--experiments must be comma-separated numbers 1-10") from exc
    invalid = selected - set(range(1, 11))
    if invalid or not selected:
        raise ValueError("--experiments must contain one or more numbers 1-10")
    return tuple(spec for spec in specs if spec.order in selected)


def _trials_for(spec: Any, settings: ResearchSettings, *, resume: bool) -> list[dict[str, Any]]:
    run_dir = settings.output_dir / "runs" / spec.experiment_id
    trials: list[dict[str, Any]] = []
    for seed in spec.seeds(settings):
        path = run_dir / f"seed-{seed}.json"
        if resume and path.is_file():
            trials.append(_read_json(path))
            print(f"[{spec.order:02}] seed {seed}: resumed", flush=True)
            continue
        started = time.perf_counter()
        try:
            result = spec.run_trial(seed, settings)
            result["duration_seconds"] = time.perf_counter() - started
            print(f"[{spec.order:02}] seed {seed}: {result['status']}", flush=True)
        except ExperimentSkipped as exc:
            result = {
                "experiment_id": spec.experiment_id,
                "seed": seed,
                "status": "skipped",
                "duration_seconds": time.perf_counter() - started,
                "systems": {},
                "comparisons": [],
                "meta": {},
                "error": str(exc),
            }
            print(f"[{spec.order:02}] seed {seed}: skipped ({exc})", flush=True)
        except Exception as exc:  # retain failure evidence and continue the suite
            result = {
                "experiment_id": spec.experiment_id,
                "seed": seed,
                "status": "failed",
                "duration_seconds": time.perf_counter() - started,
                "systems": {},
                "comparisons": [],
                "meta": {},
                "error": f"{type(exc).__name__}: {exc}",
            }
            print(f"[{spec.order:02}] seed {seed}: failed ({result['error']})", flush=True)
        _write_json(path, result)
        trials.append(result)
    return trials


def _bundle(spec: Any, trials: list[dict[str, Any]], seeds: tuple[int, ...], settings: ResearchSettings) -> dict[str, Any]:
    comparisons: list[dict[str, Any]] = []
    for system_a, system_b, metric, label in spec.comparisons:
        comparison = seed_comparison(
            trials,
            experiment_id=spec.experiment_id,
            system_a=system_a,
            system_b=system_b,
            metric=metric,
            label=label,
        )
        if comparison is not None:
            comparisons.append(comparison)
    # Frozen runs carry paired-record bootstrap and McNemar comparisons per artifact.
    comparisons.extend(
        comparison
        for trial in trials
        if trial.get("status") in {"completed", "completed_frozen"}
        for comparison in trial.get("comparisons", [])
    )
    seed_level = [item for item in comparisons if item.get("level") == "seed"]
    for adjusted, comparison in zip(
        holm([item.get("paired_t_p") for item in seed_level]), seed_level, strict=True
    ):
        comparison.update(adjusted)
    record_families: dict[str, list[dict[str, Any]]] = {}
    for comparison in comparisons:
        if comparison.get("level") == "record":
            record_families.setdefault(str(comparison.get("split", "all")), []).append(comparison)
    for family in record_families.values():
        for adjusted, comparison in zip(
            holm([item.get("p_value") for item in family]), family, strict=True
        ):
            comparison["p_holm"] = adjusted["p_holm"]
            comparison["significance_holm"] = (
                "inconclusive"
                if comparison.get("p_holm") is None
                else "significant"
                if comparison["p_holm"] < 0.05
                else "not_significant"
            )
            comparison["significance"] = comparison["significance_holm"]
    return {
        "experiment_id": spec.experiment_id,
        "title": spec.title,
        "order": spec.order,
        "hypothesis": spec.hypothesis,
        "protocol": spec.protocol,
        "limitations": list(spec.limitations),
        "seeds": list(seeds),
        "trials": trials,
        "systems": aggregate_systems(trials),
        "comparisons": comparisons,
        "meta": {},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiments", help="comma-separated experiment numbers 1-10")
    parser.add_argument("--quick", action="store_true", help="use explicitly reduced seed lists")
    parser.add_argument("--seeds", help="override all selected experiment seed lists")
    parser.add_argument("--bootstrap-resamples", type=int, default=2_000)
    parser.add_argument("--output", type=Path, default=Path("ml_engine/docs/reports/research_eval_v1"))
    parser.add_argument("--workdir", type=Path, default=Path("ml_engine/experiments/research_eval_work"))
    parser.add_argument("--frozen-root", type=Path, default=Path("ml_engine/experiments"))
    parser.add_argument("--resume", action="store_true", help="reuse existing per-seed records")
    parser.add_argument("--report-only", action="store_true", help="regenerate reports from saved per-seed records")
    args = parser.parse_args(argv)
    if args.bootstrap_resamples < 1:
        parser.error("--bootstrap-resamples must be positive")
    seed_override = None
    if args.seeds:
        try:
            seed_override = tuple(int(value.strip()) for value in args.seeds.split(","))
        except ValueError:
            parser.error("--seeds must be comma-separated integers")
        if not seed_override or len(set(seed_override)) != len(seed_override):
            parser.error("--seeds must contain unique integers")
    try:
        specs = _selected_specs(args.experiments)
    except ValueError as exc:
        parser.error(str(exc))
    settings = ResearchSettings(
        output_dir=args.output,
        workdir=args.workdir,
        frozen_root=args.frozen_root,
        quick=args.quick,
        bootstrap_resamples=args.bootstrap_resamples,
        seed_override=seed_override,
    )
    started_at = datetime.now(UTC)
    started = time.perf_counter()
    bundles = []
    for spec in specs:
        seeds = spec.seeds(settings)
        if args.report_only:
            trials = []
            for seed in seeds:
                path = settings.output_dir / "runs" / spec.experiment_id / f"seed-{seed}.json"
                if path.is_file():
                    trials.append(_read_json(path))
                else:
                    trials.append({
                        "experiment_id": spec.experiment_id,
                        "seed": seed,
                        "status": "skipped",
                        "duration_seconds": 0.0,
                        "systems": {},
                        "comparisons": [],
                        "meta": {},
                        "error": "no saved trial record",
                    })
        else:
            trials = _trials_for(spec, settings, resume=args.resume)
        bundles.append(_bundle(spec, trials, seeds, settings))
    recorded_trial_seconds = sum(
        float(trial.get("duration_seconds") or 0.0)
        for bundle in bundles
        for trial in bundle["trials"]
    )
    manifest = generate_reports(
        bundles,
        settings,
        started_at=started_at,
        duration_seconds=max(time.perf_counter() - started, recorded_trial_seconds),
    )
    print(f"Reports written to {manifest['output_dir']}", flush=True)
    return 0 if all(
        trial.get("status") in {"completed", "completed_frozen"}
        for bundle in bundles
        for trial in bundle["trials"]
    ) else 1


if __name__ == "__main__":
    sys.exit(main())
