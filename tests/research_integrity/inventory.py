"""Discovery of research artifacts across owner areas.

Covers DeepSeek's ml_engine experiments/research_evaluation, Qwen's
knowledge_security/research tree (experiments, results, figures, paper,
bibliography, statistics) and Cline's digital_twin research_eval output.
Static filesystem inspection only — nothing is executed or fabricated.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@dataclass
class ExperimentDir:
    path: Path
    owner: str
    report: Path | None = None
    dataset_ref: dict | None = None
    dataset_summary: dict | None = None
    registry: dict | None = None
    extra: dict = field(default_factory=dict)


def _load_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def experiment_dirs() -> list[ExperimentDir]:
    """Every directory that looks like a completed experiment run."""
    dirs: list[ExperimentDir] = []
    for base, owner in (
        (ROOT / "ml_engine" / "experiments", "DeepSeek"),
        (ROOT / "ml_engine" / "docs" / "reports", "DeepSeek"),
    ):
        if not base.is_dir():
            continue
        for d in sorted(base.rglob("*")):
            if not d.is_dir():
                continue
            report = d / "experiment_report.md"
            ds_ref = _load_json(d / "dataset_reference.json")
            ds_sum = _load_json(d / "dataset_summary.json")
            reg = _load_json(d / "registry.json")
            if report.exists() or ds_ref or ds_sum or reg:
                dirs.append(ExperimentDir(
                    path=d, owner=owner, report=report if report.exists() else None,
                    dataset_ref=ds_ref, dataset_summary=ds_sum, registry=reg))
    return dirs


def research_tree() -> dict[str, list[Path]]:
    """Qwen's research artifact groups."""
    base = ROOT / "knowledge_security" / "research"
    groups = {
        "results": sorted((base / "results").glob("*.json")) if (base / "results").is_dir() else [],
        "figures": sorted((base / "figures").glob("*")) if (base / "figures").is_dir() else [],
        "paper": sorted((base / "paper").glob("*.tex")) if (base / "paper").is_dir() else [],
        "bib": [base / "references.bib"] if (base / "references.bib").exists() else [],
        "stats": sorted((base / "statistical_analysis").glob("*.py")),
        "ablation": [base / "ablation_studies" / "ABLATION_STUDY.md"]
        if (base / "ablation_studies" / "ABLATION_STUDY.md").exists() else [],
        "eval_scripts": list(base.glob("*.py")),
    }
    return groups


def twin_results() -> list[Path]:
    base = ROOT / "digital_twin" / "research_eval" / "results"
    return sorted(base.glob("*")) if base.is_dir() else []
