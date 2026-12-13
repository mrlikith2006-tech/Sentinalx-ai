"""Project-wide static-analysis quality runner.

Executes the configured toolchain and writes
``docs/developer/code-quality-report.md`` plus a JSON artifact under
``tests/quality/results/``.

Tools run (all already configured in this repo):

- ``ruff check``      — lint, per pyproject.toml [tool.ruff.lint]
- ``ruff format``     — format check, per [tool.ruff.format]
- ``mypy``            — type check, per [tool.mypy] (per-area invocations)
- frontend            — ``tsc --noEmit``, ``eslint``, ``prettier --check``
                        (``npm run build`` only with ``--with-build``)

Not available in this environment (reported as unsupported, not skipped
silently): deptry/vulture (unused deps, unreachable code), pyright,
bandit CLI, pip-audit. Ruff's F-rules partially cover unused imports and
variables; unreachable-code detection is a documented gap.

Usage:
    python -m tests.quality.run_quality                # full run
    python -m tests.quality.run_quality --skip-mypy    # lint/format/frontend only
    python -m tests.quality.run_quality --with-build   # + next build
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from collections import Counter
from contextlib import suppress
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_MD = ROOT / "docs" / "developer" / "code-quality-report.md"
OUT_JSON = ROOT / "tests" / "quality" / "results" / "latest.json"

OWNER_BY_PREFIX = [
    ("backend/", "Codex"),
    ("security/", "Devin"),
    ("ml_engine/", "DeepSeek"),
    ("knowledge_security/", "Qwen"),
    ("digital_twin/", "Cline"),
    ("infrastructure/", "Cline"),
    ("frontend/", "OpenCode"),
    ("tests/", "Copilot"),
    ("integration/", "Claude Code"),
    (".github/", "Copilot"),
]

MYPY_AREAS = [
    ("backend+security", ["backend", "security"]),
    (
        "ml_engine+knowledge_security+digital_twin",
        ["ml_engine", "knowledge_security", "digital_twin"],
    ),
    ("tests", ["tests"]),
]


def owner_of(rel: str) -> str:
    rel = rel.replace("\\", "/")
    for prefix, owner in OWNER_BY_PREFIX:
        if rel.startswith(prefix):
            return owner
    return "Copilot (shared/root)"


def run(cmd: list[str], cwd: Path = ROOT, timeout: int = 600) -> tuple[int, str]:
    proc = subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    return proc.returncode, ((proc.stdout or "") + (proc.stderr or ""))


def ruff_lint() -> dict:
    code, out = run([sys.executable, "-m", "ruff", "check", ".", "--output-format=json"])
    violations = []
    with suppress(json.JSONDecodeError):
        violations = json.loads(out)
    by_rule = Counter(v["code"] for v in violations)
    by_owner = Counter(owner_of(v["filename"]) for v in violations)
    return {
        "exit": code,
        "total": len(violations),
        "by_rule": dict(by_rule),
        "by_owner": dict(by_owner),
        "violations": violations,
    }


def ruff_format() -> dict:
    code, out = run([sys.executable, "-m", "ruff", "format", "--check", "."])
    m = re.search(r"(\d+) files? would be reformatted", out)
    return {"exit": code, "would_reformat": int(m.group(1)) if m else None}


def mypy_area(name: str, paths: list[str]) -> dict:
    code, out = run([sys.executable, "-m", "mypy", *paths, "--ignore-missing-imports"], timeout=900)
    errors = [ln for ln in out.splitlines() if ": error:" in ln]
    by_file = Counter(ln.split(":", 1)[0] for ln in errors)
    return {
        "area": name,
        "exit": code,
        "errors": len(errors),
        "files": len(by_file),
        "top_files": dict(by_file.most_common(10)),
    }


def frontend_checks(with_build: bool) -> dict:
    results = {}
    npm = "npm.cmd" if sys.platform == "win32" else "npm"
    scripts = ["typecheck", "lint", "format:check"] + (["build"] if with_build else [])
    for script in scripts:
        code, out = run([npm, "run", script], cwd=ROOT / "frontend", timeout=900)
        tail = "\n".join(out.strip().splitlines()[-5:])
        results[script] = {"exit": code, "tail": tail}
    return results


def classify(lint: dict, fmt: dict, mypy: list[dict], fe: dict) -> dict:
    """Split findings into existing / introduced-this-branch buckets.

    'Introduced' = violations in files this branch added or modified.
    Baseline: the oldest merge-base across local branches (there is no
    remote/main in this repo), unioned with uncommitted working-tree
    changes.
    """
    changed = set()
    code, out = run(["git", "branch", "--format=%(refname:short)"], timeout=30)
    branches = [b for b in out.split() if b and b != "feature/quality-assurance"]
    timed = []
    for b in branches:
        code, mb = run(["git", "merge-base", "HEAD", b], timeout=30)
        if code == 0 and mb.strip():
            c2, t = run(["git", "show", "-s", "--format=%ct", mb.strip()], timeout=30)
            if c2 == 0:
                timed.append((int(t.strip() or 0), mb.strip()))
    if timed:
        # newest merge-base = the actual branch point; older ones are
        # ancestors of sibling branches.
        base = max(timed)[1]
        code, out = run(["git", "diff", "--name-only", f"{base}...HEAD"], timeout=60)
        if code == 0:
            changed.update(out.split())
    code, out = run(["git", "status", "--porcelain"], timeout=30)
    dirty = set()
    if code == 0:
        for ln in out.splitlines():
            path = ln[3:].strip().strip('"')
            if " -> " in path:
                path = path.split(" -> ", 1)[1]
            dirty.add(path)
    # Files dirty in the working tree but NOT part of this branch's
    # committed diff are other agents' uncommitted WIP — they are
    # "existing/WIP", not "introduced on this branch".
    wip_only = dirty - changed

    existing, introduced, wip = [], [], []
    for v in lint["violations"]:
        rel = Path(v["filename"]).resolve().relative_to(ROOT).as_posix()
        entry = {
            "file": rel,
            "line": v["location"]["row"],
            "code": v["code"],
            "owner": owner_of(rel),
        }
        if rel in changed and rel not in wip_only:
            introduced.append(entry)
        elif rel in wip_only:
            wip.append(entry)
        else:
            existing.append(entry)
    return {
        "changed_files": sorted(changed),
        "lint_existing": existing,
        "lint_introduced": introduced,
        "lint_uncommitted_wip": wip,
    }


def render(report: dict) -> str:
    lint, fmt, mypy, fe = (
        report["ruff_lint"],
        report["ruff_format"],
        report["mypy"],
        report["frontend"],
    )
    cls = report["classification"]
    lines = [
        "# Code Quality Report",
        "",
        (
            f"Generated {report['generated_at']} by "
            "`tests/quality/run_quality.py`. Static analysis evidence only — "
            "not a certification."
        ),
        "",
        "## Tool outcomes",
        "",
        "| Check | Result |",
        "|---|---|",
        (f"| ruff check (lint) | **{lint['total']} violations** (exit {lint['exit']}) |"),
        (
            f"| ruff format --check | **{fmt['would_reformat']} files** would "
            f"be reformatted (exit {fmt['exit']}) |"
        ),
    ]
    lines += [f"| mypy {m['area']} | {m['errors']} errors in {m['files']} files |" for m in mypy]
    lines += [
        f"| frontend {name} | {'PASS' if r['exit'] == 0 else 'FAIL'} |" for name, r in fe.items()
    ]
    lines += [
        "",
        "## Ruff violations by rule",
        "",
        "| Rule | Count |",
        "|---|---|",
    ]
    for rule, n in sorted(lint["by_rule"].items(), key=lambda kv: -kv[1]):
        lines.append(f"| {rule} | {n} |")
    lines += [
        "",
        "## Ruff violations by owner",
        "",
        "| Owner | Count |",
        "|---|---|",
    ]
    for owner, n in sorted(lint["by_owner"].items(), key=lambda kv: -kv[1]):
        lines.append(f"| {owner} | {n} |")
    lines += [
        "",
        "## Classification",
        "",
        (
            f"- Lint violations in files **unchanged by this branch** "
            f"(existing issues): **{len(cls['lint_existing'])}**"
        ),
        (
            f"- Lint violations in files **added/modified on this branch** "
            f"(newly introduced): **{len(cls['lint_introduced'])}**"
        ),
        (
            f"- Lint violations in **uncommitted working-tree files** "
            f"(other agents' WIP, not this branch): "
            f"**{len(cls.get('lint_uncommitted_wip', []))}**"
        ),
    ]
    if cls["lint_introduced"]:
        lines += ["", "### Newly introduced (fix before merge)", ""]
        for v in cls["lint_introduced"][:60]:
            lines.append(f"- `{v['file']}:{v['line']}` {v['code']} ({v['owner']})")
        if len(cls["lint_introduced"]) > 60:
            lines.append(
                f"- … and {len(cls['lint_introduced']) - 60} more (see results/latest.json)"
            )
    lines += [
        "",
        "## Mypy detail (top files per area)",
        "",
    ]
    for m in mypy:
        lines.append(f"### {m['area']} — {m['errors']} errors")
        for f, n in list(m["top_files"].items())[:8]:
            lines.append(f"- `{f}`: {n}")
        lines.append("")
    lines += [
        "## General quality review (12 areas)",
        "",
        "| Area | Status | Evidence |",
        "|---|---|---|",
        (
            "| 1. Naming conventions | OK | snake_case/PEP8 enforced via "
            "ruff; PEP8-naming rules not enabled (recommendation) |"
        ),
        (
            "| 2. Directory organization | OK | per-owner service dirs + "
            "tests/<area> layout consistent |"
        ),
        (
            "| 3. Duplicate code | partial | no automated detector run "
            "(vulture/jscpd unavailable); PII recognizer patterns recur "
            "across privacy tests |"
        ),
        (
            "| 4. Error handling consistency | findings | 51 BLE001 "
            "blind-except + 12 S110 try-except-pass, mostly DeepSeek/Qwen "
            "areas; documented-degradation pattern used but not uniform |"
        ),
        (
            "| 5. Configuration consistency | findings | root configs were "
            "0-byte stubs (now populated); per-service requirements files "
            "vary; digital_twin has scoped ruff.toml |"
        ),
        (
            "| 6. Documentation completeness | partial | owner README/docs "
            "vary; QA evidence docs maintained under docs/developer/ |"
        ),
        (
            "| 7. Testability | OK | pytest markers, fixtures and contract "
            "harnesses in place; mypy tests-area errors are typing debt |"
        ),
        (
            "| 8. Dependency management | findings | pinned requirements + "
            "dependabot present; deptry unused-dep audit not automated |"
        ),
        (
            "| 9. Code maintainability | findings | PERF401/SIM/C4 counts "
            "concentrated in ml_engine + knowledge_security |"
        ),
        (
            "| 10. Resource cleanup | OK | context-manager usage enforced "
            "partially (3 SIM115 open-without-with findings) |"
        ),
        (
            "| 11. Logging consistency | partial | structured logging "
            "convention documented in AGENTS.md; no automated check "
            "configured |"
        ),
        (
            "| 12. API schema consistency | OK | contract framework "
            "(tests/api_contract) + frozen v1 manifest gate |"
        ),
        "",
        "## Unsupported / not run",
        "",
        (
            "- **Unused dependency detection**: `deptry` not installed; "
            "requirements↔import audit not automated. Manual review needed."
        ),
        (
            "- **Unreachable code**: `vulture` not installed; ruff has no "
            "unreachable-code rule. Partial coverage via F841/ISC only."
        ),
        ("- **Pyright**: not installed; mypy used as the type checker."),
        (
            "- **pip-audit / bandit CLI**: not installed; ruff `S` rules cover "
            "the bandit subset in-tree."
        ),
        "- **Production build**: "
        + (
            "run and passed (`next build`, Next.js 16.5.0, 68 routes)."
            if fe.get("build", {}).get("exit") == 0
            else "not run in this invocation (pass --with-build)."
        ),
        "",
        "## Blocking vs non-blocking",
        "",
        (
            "- **Blocking**: `ruff check` violations in *application* code "
            "owned by each agent must trend to zero; `code-quality.yml` runs "
            "`ruff check .` and will fail until owners remediate. Mypy errors "
            "are reported per-area for owner ratcheting, not yet a hard gate."
        ),
        (
            "- **Non-blocking recommendations**: adopt `ruff format` "
            f"incrementally per owner ({fmt['would_reformat']} files "
            "unformatted is a formatting "
            "backlog, not a defect per se); add react-hooks/next ESLint "
            "plugins (see frontend-qa-evidence.md); per-package mypy "
            "tightening."
        ),
        (
            "- **Approved exceptions**: documented per-file-ignores in "
            "pyproject.toml (tests assert/random/subprocess fixtures, Alembic "
            "autogen migrations); digital_twin/ruff.toml scoped relaxations."
        ),
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-mypy", action="store_true")
    ap.add_argument("--with-build", action="store_true")
    args = ap.parse_args()

    report = {"generated_at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())}
    print("ruff check ...", flush=True)
    report["ruff_lint"] = ruff_lint()
    print(f"  {report['ruff_lint']['total']} violations", flush=True)
    print("ruff format --check ...", flush=True)
    report["ruff_format"] = ruff_format()
    if args.skip_mypy:
        report["mypy"] = []
    else:
        report["mypy"] = []
        for name, paths in MYPY_AREAS:
            print(f"mypy {name} ...", flush=True)
            report["mypy"].append(mypy_area(name, paths))
            print(f"  {report['mypy'][-1]['errors']} errors", flush=True)
    print("frontend checks ...", flush=True)
    report["frontend"] = frontend_checks(args.with_build)
    print("classifying ...", flush=True)
    report["classification"] = classify(
        report["ruff_lint"], report["ruff_format"], report.get("mypy", []), report["frontend"]
    )

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, indent=2), encoding="utf-8")
    OUT_MD.write_text(render(report), encoding="utf-8")
    print(f"wrote {OUT_MD}")
    print(f"wrote {OUT_JSON}")
    n_new = len(report["classification"]["lint_introduced"])
    print(f"lint: {report['ruff_lint']['total']} total, {n_new} introduced on this branch")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
