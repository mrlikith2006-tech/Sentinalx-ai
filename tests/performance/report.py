"""Render docs/developer/performance-report.md from recorded results.

Reads ``tests/performance/results/*.json`` (latest per benchmark) and
``baselines/`` for comparison. Reports actual measurements and
environmental limitations — never fabricates numbers for benchmarks
that did not run.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tests.performance import harness  # noqa: E402
from tests.performance.registry import BENCHMARKS, BY_ID  # noqa: E402

OUT = ROOT / "docs" / "developer" / "performance-report.md"


def _latest_per_bench() -> dict[str, dict]:
    latest = {}
    if not harness.RESULTS.is_dir():
        return latest
    for p in sorted(harness.RESULTS.glob("*.json")):
        bench = p.name.split("-")[0] if "-" in p.name else p.stem
        # filename is <ID>-<timestamp>.json; ID itself contains '-'
        for bid in BY_ID:
            if p.name.startswith(bid + "-"):
                bench = bid
                break
        try:
            latest[bench] = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
    return latest


def _metric_row(label, stats, key):
    v = stats.get(key)
    return f"| {label} | {v if v is not None else 'n/a'} |"


def render(generated: str) -> str:
    latest = _latest_per_bench()
    lines = [
        "# Performance regression report",
        "",
        f"Generated: {generated}",
        "",
        "Central framework: `tests/performance/` (registry + harness +",
        "run/compare/report). **All thresholds are provisional** pending",
        "validation on recorded hardware; shared CI runners are noisy.",
        "",
        "## Wired benchmarks (measured here)",
        "",
        (
            "| Benchmark | Owner | Profile | n | Mean ms | P50 | P95 | P99 | "
            "Err% | vs baseline |"
        ),
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    measured = 0
    for b in BENCHMARKS:
        if b.status != "wired":
            continue
        r = latest.get(b.id)
        if r is None:
            lines.append(f"| `{b.id}` {b.title} | {b.owner} | — | — | "
                         "**NOT_RUN** | — | — | — | — | no result |")
            continue
        measured += 1
        st = r.get("stats", {})
        base = harness.load_baseline(b.id)
        delta = ""
        if base:
            old = (base.get("result", {}).get("stats") or {}).get("p95_ms")
            new = st.get("p95_ms")
            if old and new:
                delta = f"{(new - old) / old * 100:+.1f}% p95"
        err = (r.get("error_rate") or 0) * 100
        lines.append(
            f"| `{b.id}` {b.title} | {b.owner} | {r.get('profile','?')} | "
            f"{st.get('n','?')} | {st.get('mean_ms','?')} | "
            f"{st.get('p50_ms','?')} | {st.get('p95_ms','?')} | "
            f"{st.get('p99_ms','n/a (<100 samples)')} | {err:.2f} | {delta or '—'} |")
    lines += [
        "",
        f"Measured this environment: **{measured}** wired benchmark(s).",
        "",
        "## Delegated benchmarks (authoritative owner harnesses)",
        "",
        "| Benchmark | Owner | Harness |",
        "|---|---|---|",
    ]
    for b in BENCHMARKS:
        if b.status == "owner-suite":
            lines.append(f"| `{b.id}` {b.title} | {b.owner} | `{b.runner}` |")
    planned = [b for b in BENCHMARKS if b.status == "planned"]
    if planned:
        lines += ["", "## Planned (no harness yet)", ""]
        lines += [f"- `{b.id}` {b.title} — {b.notes}" for b in planned]
    env = harness.capture_environment()
    lines += [
        "",
        "## Environment of this report",
        "",
        f"- OS: {env['os']}",
        f"- Python: {env['python']}",
        f"- CPU count: {env['cpu_count']}",
        f"- GPU: {env['gpu']}",
        "",
        "## Limitations",
        "",
        "- Wired benchmarks use mocks/in-memory transports: they measure",
        "  code-path cost, not production latency (DB, network, GPU).",
        "- Async workloads pay per-call `asyncio.run` overhead; treat",
        "  absolute values as relative regression signals only.",
        "- p99 is only reported when n>=100 (small profiles suppress it).",
        "- Comparisons require matching OS/Python/profile; CPU-count",
        "  mismatches are flagged low-comparability, not hidden.",
        "- Owner-suite numbers live in each owner's evidence docs; this",
        "  report does not duplicate or restate them.",
        "- No uncontrolled workloads or external services were used.",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    generated = datetime.now(UTC).isoformat(timespec="seconds")
    OUT.write_text(render(generated), encoding="utf-8")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
