"""Release quality-gate registry, evaluator, and report renderer.

Defines the proposed release quality targets (per-component coverage,
mandatory invariants, builds, security findings) and evaluates observed
per-gate results into explicit states:

    PASSED | FAILED | BLOCKED | NOT_RUN | NOT_APPLICABLE

Phase 7 gates are component-level checks that must pass for merge.
Phase 8 gates cover the fully integrated system and report NOT_RUN until
``SENTINEL_E2E_URL``-style integrated evidence exists — they are never
marked passed without real results.

Coverage targets are *proposed acceptance targets* requiring verification
and human approval; they are reported with their actual measured values
and do not fail the workflow until approved (``enforcement="proposed"``).
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


class GateState(StrEnum):
    PASSED = "PASSED"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"
    NOT_RUN = "NOT_RUN"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class Phase(StrEnum):
    COMPONENT = "phase7-component"
    SYSTEM = "phase8-system"


class Enforcement(StrEnum):
    GATE = "gate"          # fails the workflow when not PASSED
    ADVISORY = "advisory"  # reported, never fails
    PROPOSED = "proposed"  # acceptance target pending human approval


@dataclass(frozen=True)
class Gate:
    id: str
    title: str
    phase: Phase
    enforcement: Enforcement
    owner: str
    description: str
    # for coverage gates: repo-relative path prefixes whose files count
    # toward the measured component (never an aggregate of everything)
    coverage_paths: tuple[str, ...] = ()
    target: float | None = None


# --------------------------------------------------------------------------
# Proposed release quality targets (require verification + human approval)
# --------------------------------------------------------------------------
COVERAGE_TARGETS = {
    "backend": 85.0,
    "authorization": 90.0,
    "ml_engine": 85.0,
    "knowledge_security": 85.0,
    "privacy_retrieval": 90.0,
    "digital_twin": 85.0,
    "frontend": 85.0,
}

GATES: list[Gate] = [
    # -- repository / configuration --
    Gate("G-CONFIG-REQUIRED", "Required configuration files present",
         Phase.COMPONENT, Enforcement.GATE, "Copilot",
         "pyproject.toml, pytest.ini, .editorconfig, .pre-commit-config.yaml, "
         "dependabot.yml, AGENTS.md and contract index exist and parse"),
    Gate("G-HANDOFF-REPORTS", "Required handoff reports present",
         Phase.COMPONENT, Enforcement.GATE, "Copilot",
         "docs/agent_handoffs phase completion reports and matrices_v1.md exist"),
    Gate("G-DOCS-COMPLETENESS", "QA evidence documentation present",
         Phase.COMPONENT, Enforcement.GATE, "Copilot",
         "docs/developer evidence reports and README are present and non-empty"),
    # -- static quality --
    Gate("G-PY-SYNTAX", "Python syntax validation",
         Phase.COMPONENT, Enforcement.GATE, "Copilot",
         "compileall over backend, security, ml_engine, knowledge_security, "
         "digital_twin, integration, tests"),
    Gate("G-PY-LINT", "Python linting (tests/ gate)",
         Phase.COMPONENT, Enforcement.GATE, "Copilot",
         "ruff check tests/ — the QA-owned tree is held to zero violations"),
    Gate("G-PY-LINT-REPO", "Python linting (service trees, advisory)",
         Phase.COMPONENT, Enforcement.ADVISORY, "per-owner",
         "repo-wide ruff baseline pending owner remediation (see "
         "code-quality-report.md); reported, not blocking"),
    Gate("G-PY-FORMAT", "Python formatting (advisory)",
         Phase.COMPONENT, Enforcement.ADVISORY, "per-owner",
         "ruff format --check; formatting backlog is non-blocking"),
    Gate("G-PY-TYPING", "Python static typing (advisory)",
         Phase.COMPONENT, Enforcement.ADVISORY, "per-owner",
         "mypy baseline ~1.2k errors owned per-area; ratcheting in progress"),
    Gate("G-TS-TYPECHECK", "TypeScript type checking",
         Phase.COMPONENT, Enforcement.GATE, "OpenCode",
         "tsc --noEmit (via npm run typecheck)"),
    Gate("G-ESLINT", "ESLint",
         Phase.COMPONENT, Enforcement.GATE, "OpenCode", "npm run lint"),
    Gate("G-PRETTIER", "Frontend formatting",
         Phase.COMPONENT, Enforcement.GATE, "OpenCode", "npm run format:check"),
    # -- dependency / contract consistency --
    Gate("G-DEP-CONSISTENCY", "Dependency specification & lockfile consistency",
         Phase.COMPONENT, Enforcement.GATE, "Copilot",
         "requirements manifests parse; package-lock.json consistent with "
         "package.json (detail owned by dependency-check.yml)"),
    Gate("G-API-CONTRACT", "API contract compatibility",
         Phase.COMPONENT, Enforcement.GATE, "Copilot",
         "tests/api_contract suite — schema/freeze/breaking-change checks"),
    # -- mandatory invariants --
    Gate("G-SEC-INVARIANTS", "Mandatory security invariants (SR-01..SR-28)",
         Phase.COMPONENT, Enforcement.GATE, "Copilot",
         "tests/security_regression/build_matrix.py — 100% of mandatory "
         "invariants must pass; any failure blocks release"),
    # -- proposed coverage targets (per component, never aggregated) --
    Gate("G-COV-BACKEND", "Core backend logic coverage",
         Phase.COMPONENT, Enforcement.PROPOSED, "Codex",
         "line coverage of backend/ application code",
         coverage_paths=("backend/",), target=COVERAGE_TARGETS["backend"]),
    Gate("G-COV-AUTHORIZATION", "Critical authorization logic coverage",
         Phase.COMPONENT, Enforcement.PROPOSED, "Devin",
         "line coverage of security/ Zero Trust code",
         coverage_paths=("security/",), target=COVERAGE_TARGETS["authorization"]),
    Gate("G-COV-ML", "Core ML application logic coverage",
         Phase.COMPONENT, Enforcement.PROPOSED, "DeepSeek",
         "line coverage of ml_engine/ application code",
         coverage_paths=("ml_engine/",), target=COVERAGE_TARGETS["ml_engine"]),
    Gate("G-COV-KNOWLEDGE", "Core knowledge security logic coverage",
         Phase.COMPONENT, Enforcement.PROPOSED, "Qwen",
         "line coverage of knowledge_security/ application code",
         coverage_paths=("knowledge_security/",),
         target=COVERAGE_TARGETS["knowledge_security"]),
    Gate("G-COV-PRIVACY-RETRIEVAL",
         "Critical privacy and retrieval authorization coverage",
         Phase.COMPONENT, Enforcement.PROPOSED, "Qwen",
         "line coverage of knowledge_security/privacy + rag_security only — "
         "reported separately so critical logic is not diluted",
         coverage_paths=("knowledge_security/privacy/",
                         "knowledge_security/rag_security/"),
         target=COVERAGE_TARGETS["privacy_retrieval"]),
    Gate("G-COV-TWIN", "Core digital twin logic coverage",
         Phase.COMPONENT, Enforcement.PROPOSED, "Cline",
         "line coverage of digital_twin/ application code",
         coverage_paths=("digital_twin/",),
         target=COVERAGE_TARGETS["digital_twin"]),
    Gate("G-COV-FRONTEND", "Core frontend logic coverage",
         Phase.COMPONENT, Enforcement.PROPOSED, "OpenCode",
         "line coverage of verified frontend core modules "
         "(scripts/core-coverage.mjs enforces 85% on the core set)",
         target=COVERAGE_TARGETS["frontend"]),
    # -- production builds --
    Gate("G-BUILD-PYTHON", "Python package/deploy artifact validation",
         Phase.COMPONENT, Enforcement.ADVISORY, "per-owner",
         "services deploy via Dockerfiles; lockfile resolution verified in "
         "dependency-check.yml; container builds owned by cd.yml"),
    Gate("G-BUILD-FRONTEND", "Frontend production build",
         Phase.COMPONENT, Enforcement.GATE, "OpenCode",
         "next build must succeed"),
    # -- Phase 8 system gates (NOT_RUN until integrated system exists) --
    Gate("G-E2E-ACCEPTANCE", "Full-system acceptance workflows (ACC-01..18)",
         Phase.SYSTEM, Enforcement.GATE, "Claude Code",
         "requires integrated services + SENTINEL_E2E_URL; contracts are "
         "defined and gated in tests/end_to_end"),
    Gate("G-INTEGRATED-CONTRACTS", "Cross-service integrated contract checks",
         Phase.SYSTEM, Enforcement.GATE, "Claude Code",
         "live provider/consumer verification against running services"),
]

GATE_BY_ID = {g.id: g for g in GATES}


@dataclass
class GateResult:
    gate: Gate
    state: GateState
    actual: str | None = None
    detail: str = ""
    evidence: str = ""


def _read_observations(results_dir: Path) -> dict[str, dict]:
    obs = {}
    if not results_dir.is_dir():
        return obs
    for p in results_dir.glob("*.json"):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if data.get("gate"):
            obs[data["gate"]] = data
    return obs


def _subtree_counts(cov_json: Path, prefixes: tuple[str, ...]) -> tuple[int, int]:
    """(covered_lines, num_statements) over files under the given prefixes.

    Test code itself is excluded so coverage measures application logic,
    not the tests that exercise it.
    """
    try:
        data = json.loads(cov_json.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return 0, 0
    covered = statements = 0
    for fpath, meta in (data.get("files") or {}).items():
        norm = fpath.replace("\\", "/")
        parts = norm.split("/")
        if "tests" in parts or "test" in parts or parts[-1].startswith("test_"):
            continue
        if any(norm.startswith(p) or f"/{p}" in norm for p in prefixes):
            s = (meta or {}).get("summary") or {}
            covered += int(s.get("covered_lines", 0))
            statements += int(s.get("num_statements", 0))
    return covered, statements


def evaluate(results_dir: Path, phase8_enabled: bool = False) -> list[GateResult]:
    obs = _read_observations(results_dir)
    results: list[GateResult] = []
    for gate in GATES:
        if gate.phase == Phase.SYSTEM and not phase8_enabled:
            results.append(GateResult(gate, GateState.NOT_RUN,
                                      detail="Phase 8 — integrated system "
                                             "not yet available"))
            continue

        # coverage gates: aggregate COVRAW observations per component paths
        if gate.coverage_paths:
            covered = statements = 0
            evidence = ""
            for key, data in obs.items():
                if not key.startswith("COVRAW-"):
                    continue
                cpath = data.get("coverage_json")
                if not cpath:
                    continue
                cfile = Path(cpath)
                if not cfile.is_absolute():
                    cfile = results_dir / cpath
                c, s = _subtree_counts(cfile, gate.coverage_paths)
                covered += c
                statements += s
                evidence = evidence or str(cpath)
            if not statements:
                results.append(GateResult(
                    gate, GateState.NOT_RUN,
                    detail="no coverage measurement produced"))
                continue
            pct = covered / statements * 100
            actual = f"{pct:.1f}%"
            ok = pct >= (gate.target or 0)
            results.append(GateResult(
                gate,
                GateState.PASSED if ok else GateState.FAILED,
                actual=actual,
                detail=f"target {gate.target:.0f}% "
                       f"({'met' if ok else 'NOT met'}) — proposed, "
                       "pending human approval",
                evidence=evidence))
            continue

        data = obs.get(gate.id)
        if data is None:
            results.append(GateResult(gate, GateState.NOT_RUN,
                                      detail="no result artifact produced"))
            continue
        status = data.get("status")
        actual = data.get("actual")
        detail = data.get("detail") or ""
        if status == "success":
            state = GateState.PASSED
        elif status == "failure":
            state = GateState.FAILED
        else:
            state = GateState.NOT_RUN
        results.append(GateResult(gate, state, actual=str(actual) if actual is not None else None,
                                  detail=detail))
    return results


def summarize(results: list[GateResult]) -> dict:
    counts = {s.value: 0 for s in GateState}
    for r in results:
        counts[r.state.value] += 1
    blocking = [
        r for r in results
        if r.gate.enforcement == Enforcement.GATE
        and r.state in (GateState.FAILED, GateState.BLOCKED)
    ]
    proposed = [r for r in results if r.gate.enforcement == Enforcement.PROPOSED]
    return {
        "states": counts,
        "phase7_blocking_failures": [r.gate.id for r in blocking
                                     if r.gate.phase == Phase.COMPONENT],
        "phase8_pending": [r.gate.id for r in results
                           if r.gate.phase == Phase.SYSTEM],
        "proposed_targets": [
            {"gate": r.gate.id, "target": r.gate.target,
             "actual": r.actual, "state": r.state.value}
            for r in proposed
        ],
    }


def render_report(results: list[GateResult], generated: str) -> str:
    s = summarize(results)
    lines = [
        "# Quality gate report",
        "",
        f"Generated: {generated}",
        "",
        "Gate states: **PASSED / FAILED / BLOCKED / NOT_RUN / NOT_APPLICABLE**",
        "",
        "| State | Count |",
        "|---|---|",
    ]
    lines += [f"| {k} | {v} |" for k, v in s["states"].items()]
    lines += [
        "",
        "## Phase 7 — component-level gates",
        "",
        "| Gate | Title | Owner | Enforcement | State | Actual | Detail |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in results:
        if r.gate.phase != Phase.COMPONENT:
            continue
        lines.append(
            f"| `{r.gate.id}` | {r.gate.title} | {r.gate.owner} | "
            f"{r.gate.enforcement} | **{r.state}** | {r.actual or '—'} | "
            f"{r.detail} |"
        )
    lines += [
        "",
        "## Phase 8 — full-system gates",
        "",
        "| Gate | Title | State | Detail |",
        "|---|---|---|---|",
    ]
    for r in results:
        if r.gate.phase != Phase.SYSTEM:
            continue
        lines.append(f"| `{r.gate.id}` | {r.gate.title} | **{r.state}** | {r.detail} |")
    lines += [
        "",
        "## Proposed release quality targets (pending human approval)",
        "",
        (
            "These coverage targets are acceptance criteria proposed for release; "
            "they are measured per component — never as an aggregate — and do "
            "not block merges until a human approves them."
        ),
        "",
        "| Gate | Target | Actual | State |",
        "|---|---|---|---|",
    ]
    for t in s["proposed_targets"]:
        lines.append(f"| `{t['gate']}` | {t['target']:.0f}% | "
                     f"{t['actual'] or '—'} | {t['state']} |")
    lines += [
        "",
        "## Verdict",
        "",
    ]
    if s["phase7_blocking_failures"]:
        lines.append(
            "**FAILED** — blocking Phase-7 gates not passing: "
            + ", ".join(f"`{g}`" for g in s["phase7_blocking_failures"])
        )
    elif any(r.state == GateState.NOT_RUN and r.gate.enforcement == Enforcement.GATE
             and r.gate.phase == Phase.COMPONENT for r in results):
        lines.append("**BLOCKED** — one or more mandatory Phase-7 gates did not run")
    else:
        lines.append("**PASSED** — all mandatory Phase-7 gates pass "
                     "(advisory/proposed items reported above)")
    lines += [
        "",
        (
            "Phase-8 system gates remain **NOT_RUN** until the integrated system "
            "exists; this report does not claim release readiness."
        ),
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("evaluate", nargs="?", default="evaluate")
    ap.add_argument("--results-dir", type=Path, default=ROOT / "results" / "gates")
    ap.add_argument("--phase8", action="store_true",
                    help="evaluate Phase-8 system gates as enabled")
    ap.add_argument("--out", type=Path,
                    default=ROOT / "docs" / "developer" / "quality-gate-report.md")
    ap.add_argument("--summary-out", type=Path, default=None)
    ap.add_argument("--strict", action="store_true",
                    help="exit 1 if any enforcement=gate check is not PASSED")
    args = ap.parse_args()

    results = evaluate(args.results_dir, phase8_enabled=args.phase8)
    generated = datetime.now(UTC).isoformat(timespec="seconds")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render_report(results, generated), encoding="utf-8")
    summary = summarize(results)
    summary["generated"] = generated
    summary_path = args.summary_out or (args.results_dir / "gate-summary.json")
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"wrote {args.out}")

    if args.strict:
        bad = [
            r.gate.id for r in results
            if r.gate.enforcement == Enforcement.GATE
            and r.state != GateState.PASSED
            and not (r.gate.phase == Phase.SYSTEM and not args.phase8)
        ]
        if bad:
            print("blocking gates not passing:", ", ".join(bad))
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
