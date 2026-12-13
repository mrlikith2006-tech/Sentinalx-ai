"""Academic-integrity & reproducibility checks for research artifacts.

Every check emits :class:`Finding` records. Statuses:

- ``pass``          — verified against recorded artifacts
- ``warn``          — discrepancy flagged for HUMAN academic review
                      (never an automatic fraud declaration)
- ``fail``          — hard violation (e.g. metric outside valid range)
- ``manual_review`` — requires human judgment (claims vs results, authors)
- ``not_run``       — tool unavailable (e.g. LaTeX)

The 27 validation areas map onto check groups below; the report renders
each area with its outcome. Nothing here fabricates experiments,
citations, authors or results.
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass

from tests.research_integrity.inventory import (
    ROOT,
    experiment_dirs,
    research_tree,
    twin_results,
)


@dataclass(frozen=True)
class Finding:
    check: str          # automated check id
    area: int           # 1..27 validation area
    subject: str
    status: str         # pass|warn|fail|manual_review|not_run
    detail: str


_SEV = {"pass": 0, "not_run": 0, "manual_review": 1, "warn": 2, "fail": 3}


def _f(check, area, subject, status, detail):
    return Finding(check, area, subject, status, detail)


# ------------------------------------------------------------- experiment --

# report-field -> (validation area, regex)
_META_FIELDS = {
    "seed": (6, r"(?im)^-?\s*Seed:"),
    "model_version": (7, r"(?i)model(s)?\s*[:\-]|selected model|artifact:"),
    "config": (8, r"(?i)config(?:uration)?\s*(?:hash|file|:)|configs/"),
    "hyperparameters": (9, r"(?i)best parameters|hyperparameter|learning_rate"),
    "hardware": (10, r"(?i)hardware|cpu|gpu|tracemalloc|host"),
    "dependencies": (11, r"(?i)scikit-learn|torch|transformers|python:"),
    "reproduction": (25, r"(?i)reproduction|reproduce|python -m "),
}


def check_experiment_metadata() -> list[Finding]:
    """Areas 6-11,25 — per-run metadata completeness, per field."""
    out = []
    dirs = experiment_dirs()
    if not dirs:
        return [_f("EXP-META", 12, "ml_engine/experiments", "fail",
                   "no experiment directories discovered")]
    for d in dirs:
        if d.report is None:
            out.append(_f("EXP-META", 12, str(d.path.relative_to(ROOT)),
                          "warn", "experiment dir lacks experiment_report.md"))
            continue
        text = d.report.read_text(encoding="utf-8", errors="replace")
        for name, (area, pat) in _META_FIELDS.items():
            ok = bool(re.search(pat, text))
            out.append(_f("EXP-META", area, d.path.name,
                          "pass" if ok else "warn",
                          f"{name} documented" if ok
                          else f"{name} not found in report"))
        has_id = d.path.name in text or re.search(
            r"experiment report — ([\w\-]+)", text[:300])
        out.append(_f("EXP-META", 12, d.path.name,
                      "pass" if has_id else "warn",
                      "experiment id consistent" if has_id
                      else "report title does not match directory id"))
    return out


def check_dataset_provenance() -> list[Finding]:
    """Areas 1-5 — dataset reference files: id, license, version, hash."""
    out = []
    dirs = [d for d in experiment_dirs() if d.dataset_ref or d.dataset_summary]
    if not dirs:
        return [_f("DATASET", 1, "experiments", "warn",
                   "no dataset_reference/dataset_summary files found")]
    for d in dirs:
        ref = d.dataset_ref or d.dataset_summary or {}
        subj = d.path.name
        for field, area in (("dataset_id", 1), ("license_id", 2),
                            ("version", 3), ("content_hash", 4)):
            val = ref.get(field)
            ok = bool(val) and val not in ("UNKNOWN", "TBD", "")
            out.append(_f("DATASET", area, f"{subj}:{field}",
                          "pass" if ok else "warn",
                          f"{field}={val}" if ok else f"{field} missing/unverified"))
        # partition documentation lives in the report, not the json
        if d.report is not None:
            text = d.report.read_text(encoding="utf-8", errors="replace")
            has_split = bool(re.search(r"(?i)split strategy|Data boundary|train \|", text))
            out.append(_f("DATASET", 5, subj, "pass" if has_split else "warn",
                          "partition documented" if has_split
                          else "no split/partition documentation in report"))
    return out


def check_metric_ranges() -> list[Finding]:
    """Area 13 — metric values must be in valid ranges."""
    out = []
    rate_names = re.compile(
        r"(?i)(accuracy|f1|precision|recall|auc|ece|fpr|fnr|leak|rate|"
        r"completion|score|similarity|overhead)")
    checked = 0

    def scan_text(text: str, subject: str):
        nonlocal checked
        for m in re.finditer(r"^\|?\s*`?([A-Za-z0-9_\- ]+?)`?\s*\|\s*"
                             r"(-?\d+\.\d+|\b0?\.\d+|\b1\.0+\b|\b0\b)\b",
                             text, re.MULTILINE):
            name, val = m.group(1).strip().lower(), float(m.group(2))
            if not rate_names.search(name):
                continue
            checked += 1
            if not (0.0 <= val <= 1.0):
                out.append(_f("METRIC-RANGE", 13, f"{subject}:{name}", "fail",
                              f"rate-like metric {name}={val} outside [0,1]"))

    for d in experiment_dirs():
        if d.report is not None:
            scan_text(d.report.read_text(encoding="utf-8", errors="replace"),
                      d.path.name)
    for p in research_tree()["results"]:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue

        def walk(node, path="", *, _subject=p.name):
            if isinstance(node, dict):
                for k, v in node.items():
                    walk(v, f"{path}.{k}" if path else k)
            elif isinstance(node, list):
                for i, v in enumerate(node):
                    walk(v, f"{path}[{i}]")
            elif (isinstance(node, float) and rate_names.search(path)
                  and not (0.0 <= node <= 1.0)):
                out.append(_f("METRIC-RANGE", 13, f"{_subject}:{path}",
                              "fail", f"{path}={node} outside [0,1]"))
        walk(data)
    out.append(_f("METRIC-RANGE", 13, "all artifacts", "pass",
                  f"scanned {checked} table metrics + results JSONs; "
                  f"{sum(1 for x in out if x.status=='fail')} out-of-range"))
    return out


def check_duplicate_ids() -> list[Finding]:
    """Area 12 — experiment identifiers unique; report title matches dir."""
    out = []
    seen: dict[str, list[str]] = {}
    for d in experiment_dirs():
        seen.setdefault(d.path.name, []).append(str(d.path))
        if d.report is not None:
            head = d.report.read_text(encoding="utf-8", errors="replace")[:300]
            m = re.search(r"experiment report — ([\w\-]+)", head)
            if m and m.group(1) not in d.path.name and d.path.name not in m.group(1):
                out.append(_f("EXP-ID", 12, d.path.name, "warn",
                              f"report id '{m.group(1)}' != dir name"))
    for name, paths in seen.items():
        if len(paths) > 1:
            out.append(_f("EXP-ID", 12, name, "fail",
                          f"duplicate experiment dir: {paths}"))
    if not any(x.status in ("warn", "fail") for x in out):
        out.append(_f("EXP-ID", 12, "experiment ids", "pass",
                      f"{len(seen)} unique experiment directories"))
    return out


def check_model_artifacts() -> list[Finding]:
    """Areas 7,21 — registry entries reference existing artifact paths."""
    out = []
    reg_path = ROOT / "ml_engine" / "models" / "registry.json"
    reg = json.loads(reg_path.read_text(encoding="utf-8")) if reg_path.exists() else {}
    entries = reg.get("entries", [])
    if not entries:
        return [_f("MODEL-ARTIFACT", 21, "ml_engine/models/registry.json",
                   "warn", "registry empty or unreadable")]
    missing_hash = sum(1 for e in entries if not e.get("artifact_hash"))
    missing_path = sum(
        1 for e in entries
        if not (ROOT / e.get("artifact_path", "")).exists())
    out.append(_f("MODEL-ARTIFACT", 21, "registry.json", "pass" if not missing_hash else "warn",
                  f"{len(entries)} entries; {missing_hash} missing artifact_hash; "
                  f"{missing_path} artifact paths not present on disk"))
    # experiment-level registries
    for d in experiment_dirs():
        if d.registry:
            ents = d.registry.get("entries", d.registry.get("artifacts", []))
            if isinstance(ents, list):
                bad = [e for e in ents
                       if isinstance(e, dict) and not e.get("artifact_hash")
                       and not e.get("hash")]
                out.append(_f("MODEL-ARTIFACT", 21, d.path.name,
                              "pass" if not bad else "warn",
                              f"{len(ents)} artifact entries, "
                              f"{len(bad)} without hash"))
    return out


# ------------------------------------------------------------- research ----

def check_figures_source_data() -> list[Finding]:
    """Area 19 — figures should have corresponding source data."""
    out = []
    tree = research_tree()
    figs = [f for f in tree["figures"] if f.suffix in (".svg", ".pdf")]
    if not figs:
        return [_f("FIGURES", 19, "research/figures", "warn",
                   "no figure files found")]
    result_names = {p.stem for p in tree["results"]}
    for fig in figs:
        stem = fig.stem
        has_source = (
            stem in result_names
            or (fig.parent / f"{stem}.pdf.txt").exists()
            or (fig.parent / f"{stem}.json").exists()
        )
        out.append(_f("FIGURES", 19, fig.name,
                      "pass" if has_source else "manual_review",
                      "source data present" if has_source
                      else "no matching results/*.json or .pdf.txt source data"))
    return out


def check_citations() -> list[Finding]:
    """Areas 22,23 — \\cite keys resolve to bib entries; bib well-formed."""
    out = []
    tree = research_tree()
    tex_files = tree["paper"]
    bib = tree["bib"][0] if tree["bib"] else None
    if bib is None or not tex_files:
        return [_f("CITATIONS", 22, "paper+bib", "warn",
                   "paper or references.bib missing")]
    bib_text = bib.read_text(encoding="utf-8", errors="replace")
    bib_keys = set(re.findall(r"@\w+\{([^,\s]+)", bib_text))
    cite_keys = set()
    for tex in tex_files:
        cite_keys.update(re.findall(r"\\cite[a-zA-Z*]*\{([^}]+)\}",
                                    tex.read_text(encoding="utf-8", errors="replace")))
    flat = {k.strip() for grp in cite_keys for k in grp.split(",")}
    missing = sorted(flat - bib_keys)
    unused = sorted(bib_keys - flat)
    out.append(_f("CITATIONS", 23, "references.bib", "pass" if bib_keys else "fail",
                  f"{len(bib_keys)} bibliography entries"))
    out.extend(
        _f("CITATIONS", 22, f"cite:{k}", "warn",
           "\\cite key has no bibliography entry")
        for k in missing
    )
    if not missing:
        out.append(_f("CITATIONS", 22, "citation resolution", "pass",
                      f"all {len(flat)} cite keys resolve; "
                      f"{len(unused)} bib entries uncited (informational)"))
    # bib field completeness
    for m in re.finditer(r"@(\w+)\{([^,]+),(.*?)\n\}", bib_text, re.DOTALL):
        body = m.group(3)
        out.extend(
            _f("CITATIONS", 22, m.group(2), "warn",
               f"bib entry missing '{req}' field")
            for req in ("author", "title", "year")
            if not re.search(rf"{req}\s*=", body)
        )
    return out


def check_latex() -> list[Finding]:
    """Area 24 — LaTeX compilation where tooling exists."""
    tool = shutil.which("pdflatex") or shutil.which("latexmk")
    if tool is None:
        return [_f("LATEX", 24, "paper/", "not_run",
                   "no pdflatex/latexmk on PATH — compilation not verified")]
    return [_f("LATEX", 24, "paper/", "manual_review",
               f"{tool} available; compilation not executed by this framework")]


def check_statistical_analysis() -> list[Finding]:
    """Areas 15,16,17 — ablation configs, stat inputs, confidence intervals."""
    out = []
    tree = research_tree()
    abl = tree["ablation"]
    out.append(_f("STATS", 15, "ABLATION_STUDY.md",
                  "pass" if abl else "warn",
                  "ablation study doc present" if abl
                  else "no ablation study configuration found"))
    results = [p for p in tree["results"] if p.suffix == ".json"]
    has_ci = False
    for p in results:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        text = json.dumps(data).lower()
        if any(k in text for k in ("ci_", "confidence", "wilson", "bootstrap", "+/-")):
            has_ci = True
    analysis_tables = ROOT / "knowledge_security/research/results/analysis_tables_v1.json"
    if analysis_tables.exists():
        data = json.loads(analysis_tables.read_text(encoding="utf-8"))
        txt = json.dumps(data).lower()
        has_ci = has_ci or any(k in txt for k in ("ci", "wilson", "bootstrap"))
    out.append(_f("STATS", 17, "results JSONs", "pass" if has_ci else "warn",
                  "confidence-interval fields present in result data"
                  if has_ci else "no CI/wilson/bootstrap fields found in results"))
    out.append(_f("STATS", 16, "statistical_analysis/", "pass"
                  if tree["stats"] else "warn",
                  f"{len(tree['stats'])} statistical analysis scripts present"))
    return out


def check_research_tables() -> list[Finding]:
    """Area 18 — result tables in paper/results.tex parse + reference data."""
    out = []
    results_tex = ROOT / "knowledge_security/research/paper/results.tex"
    if not results_tex.exists():
        return [_f("TABLES", 18, "results.tex", "warn", "results.tex missing")]
    text = results_tex.read_text(encoding="utf-8", errors="replace")
    tables = len(re.findall(r"\\begin\{tabular\}", text))
    numbers = len(re.findall(r"\d+\.\d+", text))
    out.append(_f("TABLES", 18, "results.tex", "pass" if tables else "warn",
                  f"{tables} tabular environments, {numbers} numeric literals "
                  "(manual review: claims vs recorded results)"))
    return out


def check_reproducibility_disclosure() -> list[Finding]:
    """Areas 25,26,27 — repro instructions, AI disclosure, author contributions."""
    out = []
    # repro instructions in experiment reports
    dirs = experiment_dirs()
    no_repro = [d.path.name for d in dirs
                if d.report is not None
                and not re.search(r"(?i)reproduction|reproduce|python -m ",
                                  d.report.read_text(encoding="utf-8", errors="replace"))]
    out.append(_f("REPRO", 25, "experiment reports",
                  "pass" if not no_repro else "warn",
                  f"{len(dirs) - len(no_repro)}/{len(dirs)} reports contain "
                  f"reproduction instructions" +
                  (f"; missing: {no_repro[:5]}" if no_repro else "")))
    # AI assistance / authorship disclosure — search research + docs
    candidates = [
        ROOT / "knowledge_security/research/paper",
        ROOT / "docs",
    ]
    found_ai = found_authors = False
    for base in candidates:
        if not base.is_dir():
            continue
        for p in base.rglob("*"):
            if p.suffix.lower() not in (".md", ".tex", ".txt") or not p.is_file():
                continue
            try:
                t = p.read_text(encoding="utf-8", errors="replace").lower()
            except OSError:
                continue
            if "ai assistance" in t or "ai-assisted" in t or "generated with" in t:
                found_ai = True
            if ("author contribution" in t
                    or ("contributions" in t and "author" in t)):
                found_authors = True
    out.append(_f("DISCLOSURE", 26, "repo docs", "pass" if found_ai else "manual_review",
                  "AI-assistance disclosure located" if found_ai
                  else "no explicit AI-assistance disclosure found — human review required"))
    out.append(_f("DISCLOSURE", 27, "repo docs", "pass" if found_authors else "manual_review",
                  "author-contribution documentation located" if found_authors
                  else "no author-contribution statement found — human review required"))
    return out


def check_twin_results() -> list[Finding]:
    """Cline research_eval outputs — results doc + data consistency."""
    out = []
    files = twin_results()
    if not files:
        return [_f("TWIN-EVAL", 20, "digital_twin/research_eval/results",
                   "warn", "no twin research results found")]
    names = {p.name for p in files}
    out.append(_f("TWIN-EVAL", 20, "results dir", "pass",
                  f"{len(files)} result artifacts: {sorted(names)[:6]}"))
    results_md = ROOT / "digital_twin/research_eval/results/RESULTS.md"
    if results_md.exists():
        out.append(_f("TWIN-EVAL", 20, "RESULTS.md", "pass",
                      "results narrative present"))
    return out


def check_benchmark_metadata() -> list[Finding]:
    """Area 20 — benchmark_v1.json required metadata fields."""
    out = []
    p = ROOT / "knowledge_security/research/results/benchmark_v1.json"
    if not p.exists():
        return [_f("BENCH-META", 20, "benchmark_v1.json", "warn", "missing")]
    data = json.loads(p.read_text(encoding="utf-8"))
    required = ("benchmark", "synthetic_only", "python", "experiments")
    missing = [k for k in required if k not in data]
    out.append(_f("BENCH-META", 20, "benchmark_v1.json",
                  "pass" if not missing else "warn",
                  "metadata complete" if not missing
                  else f"missing fields: {missing}"))
    if data.get("synthetic_only") is not True:
        out.append(_f("BENCH-META", 20, "benchmark_v1.json", "warn",
                      "synthetic_only flag is not true — verify data provenance"))
    return out


def check_baseline_comparisons() -> list[Finding]:
    """Area 14 — multi-seed/baseline experiment groups are consistent."""
    out = []
    work = ROOT / "ml_engine" / "experiments" / "research_eval_work"
    if not work.is_dir():
        return [_f("BASELINE-CMP", 14, "research_eval_work", "warn",
                   "no research_eval_work directory")]
    for exp_dir in sorted(work.iterdir()):
        if not exp_dir.is_dir():
            continue
        seed_dirs = [s for s in exp_dir.iterdir()
                     if s.is_dir() and s.name.startswith("seed-")]
        runs = [r for s in seed_dirs for r in s.iterdir() if r.is_dir()]
        with_report = [r for r in runs
                       if (r / "experiment_report.md").exists()]
        status = "pass" if len(with_report) >= 3 else "warn"
        out.append(_f("BASELINE-CMP", 14, exp_dir.name, status,
                      f"{len(with_report)}/{len(seed_dirs)} seed runs have "
                      "experiment reports (multi-seed comparison)"))
    # knowledge benchmark contains explicit baseline comparisons
    bench = ROOT / "knowledge_security/research/results/benchmark_v1.json"
    if bench.exists():
        data = json.loads(bench.read_text(encoding="utf-8"))
        has_baseline = "baseline" in json.dumps(data).lower()
        out.append(_f("BASELINE-CMP", 14, "benchmark_v1.json",
                      "pass" if has_baseline else "warn",
                      "baseline comparison fields present" if has_baseline
                      else "no baseline comparison fields found"))
    return out


def check_phase8_pending() -> list[Finding]:
    """Flag experiments that require the integrated system (Phase 8)."""
    return [
        _f("PHASE8", 27, "integrated experiments", "manual_review",
           "Phase 8: full-system experiments (ACC-01..18 acceptance workflows, "
           "live-service benchmarks, production-data evaluations) are pending "
           "Claude Code integration — none are claimed complete"),
    ]


ALL_CHECKS = [
    check_experiment_metadata,
    check_dataset_provenance,
    check_metric_ranges,
    check_duplicate_ids,
    check_model_artifacts,
    check_figures_source_data,
    check_citations,
    check_latex,
    check_statistical_analysis,
    check_research_tables,
    check_reproducibility_disclosure,
    check_twin_results,
    check_benchmark_metadata,
    check_baseline_comparisons,
    check_phase8_pending,
]


def run_checks() -> list[Finding]:
    findings: list[Finding] = []
    for fn in ALL_CHECKS:
        findings.extend(fn())
    return findings


def summarize(findings: list[Finding]) -> dict[str, int]:
    counts = {"pass": 0, "warn": 0, "fail": 0, "manual_review": 0, "not_run": 0}
    for f in findings:
        counts[f.status] = counts.get(f.status, 0) + 1
    return counts
