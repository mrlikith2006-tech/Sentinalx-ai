"""Required repository configuration / documentation checks.

Verifies the files every release must have — shared config, contract
index, agent handoff reports, and QA evidence docs — and records the
results as gate observations for ``release_gates.py``.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tests.quality.gate_io import DEFAULT_OUT, write_result  # noqa: E402

REQUIRED_CONFIG = [
    "pyproject.toml",
    "pytest.ini",
    ".editorconfig",
    ".pre-commit-config.yaml",
    ".github/dependabot.yml",
    "AGENTS.md",
    "backend/contracts/v1/README.md",
    "docs/agent_handoffs/matrices_v1.md",
]

REQUIRED_DOC_GLOBS = [
    "docs/developer/*-qa-evidence.md",
    "docs/agent_handoffs/PHASE_*_COMPLETION_REPORT.md",
]

MIN_EVIDENCE_DOCS = 10
MIN_PHASE_REPORTS = 5


def check() -> dict[str, tuple[str, str]]:
    """Return {gate_id: (status, detail)} for the three config gates."""
    missing_config = [p for p in REQUIRED_CONFIG if not (ROOT / p).is_file()]
    empty_config = [
        p for p in REQUIRED_CONFIG
        if (ROOT / p).is_file() and (ROOT / p).stat().st_size == 0
    ]
    config_status = "success" if not missing_config and not empty_config else "failure"
    config_detail = (
        f"missing={missing_config} empty={empty_config}"
        if config_status == "failure" else f"{len(REQUIRED_CONFIG)} files verified"
    )

    evidence = sorted(ROOT.glob("docs/developer/*-qa-evidence.md"))
    evidence = [p for p in evidence if p.stat().st_size > 0]
    reports = sorted(ROOT.glob("docs/agent_handoffs/PHASE_*_COMPLETION_REPORT.md"))
    reports = [p for p in reports if p.stat().st_size > 0]
    handoff_status = (
        "success"
        if len(reports) >= MIN_PHASE_REPORTS and (ROOT / "docs/agent_handoffs/matrices_v1.md").is_file()
        else "failure"
    )
    docs_status = "success" if len(evidence) >= MIN_EVIDENCE_DOCS else "failure"
    return {
        "G-CONFIG-REQUIRED": (config_status, config_detail),
        "G-HANDOFF-REPORTS": (
            handoff_status,
            (
                f"{len(reports)} phase reports, matrices_v1.md "
                f"{'present' if (ROOT / 'docs/agent_handoffs/matrices_v1.md').is_file() else 'MISSING'}"
            ),
        ),
        "G-DOCS-COMPLETENESS": (
            docs_status,
            (f"{len(evidence)} non-empty qa-evidence docs "
             f"(min {MIN_EVIDENCE_DOCS})"),
        ),
    }


def main() -> int:
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUT
    results = check()
    failed = False
    for gate_id, (status, detail) in results.items():
        write_result(gate_id, status, detail=detail, out_dir=out_dir)
        print(f"{gate_id}: {status} — {detail}")
        failed |= status == "failure"
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
