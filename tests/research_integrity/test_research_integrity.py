"""Contract tests for the research integrity framework."""

from __future__ import annotations

from tests.research_integrity import build_report
from tests.research_integrity.checks import run_checks, summarize
from tests.research_integrity.inventory import experiment_dirs, research_tree


def test_inventory_finds_real_artifacts():
    dirs = experiment_dirs()
    assert len(dirs) >= 10, f"expected many experiment dirs, got {len(dirs)}"
    tree = research_tree()
    assert tree["results"] and tree["paper"] and tree["bib"]


def test_all_27_areas_are_mapped():
    # every area 1..27 must appear in at least one finding
    findings = run_checks()
    areas = {f.area for f in findings}
    missing = set(range(1, 28)) - areas
    assert not missing, f"areas without findings: {missing}"


def test_finding_statuses_are_valid():
    valid = {"pass", "warn", "fail", "manual_review", "not_run"}
    for f in run_checks():
        assert f.status in valid, (f.check, f.status)
        assert 1 <= f.area <= 27


def test_no_fraud_language_in_report():
    text = build_report.render("2025-01-01T00:00:00+00:00")
    for banned in ("fraudulent", "fabricated results confirmed",
                   "peer reviewed", "published in"):
        assert banned not in text.lower(), banned
    assert "human" in text.lower()


def test_report_covers_checklist_and_limitations():
    text = build_report.render("2025-01-01T00:00:00+00:00")
    for section in ("Validation-area checklist", "Findings",
                    "Limitations", "not_run"):
        assert section in text


def test_checks_run_deterministically():
    a = summarize(run_checks())
    b = summarize(run_checks())
    assert a == b


def test_duplicate_ids_check_specifically():
    findings = run_checks()
    exp = [f for f in findings if f.check == "EXP-ID"]
    assert exp, "EXP-ID check produced no findings"
