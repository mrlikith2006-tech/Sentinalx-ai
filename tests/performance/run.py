"""CLI for the centralized performance framework.

    python tests/performance/run.py list
    python tests/performance/run.py run --bench BEN-RISK [--profile lightweight]
    python tests/performance/run.py baseline --bench BEN-RISK
    python tests/performance/run.py compare --bench BEN-RISK [--threshold 25]
    python tests/performance/run.py report

Profiles: lightweight (CI smoke) / standard / extended (research).
Owner-suite and planned benchmarks report NOT_RUN with their evidence
pointer — they are never silently substituted.
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tests.performance import harness  # noqa: E402
from tests.performance.registry import BENCHMARKS, BY_ID, validate_registry  # noqa: E402

PROFILES = ("lightweight", "standard", "extended")


def _run_wired(spec, profile: str) -> dict:
    from digital_twin.benchmarks.latency_benchmark import BenchmarkHarness

    module_name, _, func_name = spec.runner.partition(":")
    factory = getattr(importlib.import_module(module_name), func_name)
    workload = factory()
    result = BenchmarkHarness(profile).run(spec.id, workload)
    payload = result.to_dict()
    payload["environment"] = harness.capture_environment()
    payload["benchmark_meta"] = {
        "title": spec.title, "component": spec.component,
        "owner": spec.owner, "kind": spec.kind, "status": spec.status,
        "thresholds": spec.thresholds, "notes": spec.notes,
    }
    return payload


def cmd_list(_args) -> int:
    problems = validate_registry()
    for p in problems:
        print(f"REGISTRY ISSUE: {p}")
    print(f"{'id':<12} {'status':<12} {'profile':<12} {'owner':<12} title")
    for b in BENCHMARKS:
        print(f"{b.id:<12} {b.status:<12} {b.default_profile:<12} "
              f"{b.owner:<12} {b.title}")
    wired = sum(1 for b in BENCHMARKS if b.status == "wired")
    print(f"\n{wired} wired / {len(BENCHMARKS) - wired} delegated-or-planned")
    return 1 if problems else 0


def cmd_run(args) -> int:
    spec = BY_ID.get(args.bench)
    if spec is None:
        print(f"unknown benchmark {args.bench}; run `list`")
        return 2
    if spec.status != "wired":
        print(f"{spec.id}: status={spec.status} — NOT_RUN")
        print(f"  authoritative measurement: {spec.runner}")
        print(f"  notes: {spec.notes}")
        return 3
    profile = args.profile or spec.default_profile
    if profile not in PROFILES:
        print(f"unknown profile {profile}; choose {PROFILES}")
        return 2
    print(f"running {spec.id} profile={profile} (synthetic, bounded)...")
    payload = _run_wired(spec, profile)
    path = harness.write_result(spec.id, payload)
    stats = payload.get("stats", {})
    print(f"  n={stats.get('n')} mean={stats.get('mean_ms')}ms "
          f"p95={stats.get('p95_ms')}ms p99={stats.get('p99_ms')} "
          f"errors={payload.get('error_rate')}")
    print(f"  wrote {path}")
    return 0


def _pct_delta(new, old):
    if old in (None, 0):
        return None
    return (new - old) / old * 100


def cmd_compare(args) -> int:
    spec = BY_ID[args.bench]
    baseline = harness.load_baseline(spec.id)
    latest_path = harness.latest_result(spec.id)
    if baseline is None or latest_path is None:
        print(f"{spec.id}: baseline or result missing — run first")
        return 2
    current = json.loads(latest_path.read_text(encoding="utf-8"))
    base_result = baseline["result"]

    comp, reason = harness.comparable(
        current.get("environment", {}), baseline.get("environment", {}))
    if not comp:
        print(f"{spec.id}: NOT COMPARABLE — {reason}")
        return 3

    threshold = args.threshold or spec.thresholds.get("p95_regression_pct", 25.0)
    regressions = []
    for metric in ("mean_ms", "p50_ms", "p95_ms", "p99_ms"):
        new = (current.get("stats") or {}).get(metric)
        old = (base_result.get("stats") or {}).get(metric)
        if new is None or old is None:
            continue
        delta = _pct_delta(new, old)
        flag = delta is not None and delta > threshold
        if flag:
            regressions.append(metric)
        print(f"  {metric}: {old} -> {new} ms ({delta:+.1f}%)"
              f"{'  REGRESSION' if flag else ''}")
    err_new = current.get("error_rate") or 0
    err_old = base_result.get("error_rate") or 0
    err_max = spec.thresholds.get("error_rate_max", 0.01)
    if err_new > err_max:
        regressions.append("error_rate")
    print(f"  error_rate: {err_old} -> {err_new} (max {err_max})"
          f"{'  REGRESSION' if err_new > err_max else ''}")
    print(f"  comparability: {reason}; threshold: {threshold}%"
          f" ({'provisional' if spec.thresholds.get('provisional') else 'approved'})")
    if regressions:
        print(f"REGRESSION DETECTED: {', '.join(regressions)}")
        return 1
    print("no regression vs baseline")
    return 0


def cmd_baseline(args) -> int:
    spec = BY_ID[args.bench]
    path = harness.latest_result(spec.id)
    if path is None:
        print(f"{spec.id}: no result to baseline — run first")
        return 2
    result = json.loads(path.read_text(encoding="utf-8"))
    out = harness.save_baseline(spec.id, result, spec.notes)
    print(f"baseline saved (provisional): {out}")
    return 0


def cmd_report(_args) -> int:
    from tests.performance import report

    return report.main()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    for name in ("run", "baseline", "compare"):
        p = sub.add_parser(name)
        p.add_argument("--bench", required=True, choices=sorted(BY_ID))
        if name == "run":
            p.add_argument("--profile", choices=PROFILES)
        if name == "compare":
            p.add_argument("--threshold", type=float)
    sub.add_parser("report")
    args = ap.parse_args()
    return {
        "list": cmd_list, "run": cmd_run, "baseline": cmd_baseline,
        "compare": cmd_compare, "report": cmd_report,
    }[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
