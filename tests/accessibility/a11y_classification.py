"""Accessibility finding classification — WCAG 2.2 AA issue taxonomy.

Maps raw axe-core impacts and runner check outcomes onto the project
severity scale used in accessibility reports:

- CRITICAL — blocks a task for assistive-technology users or violates a
  Level A requirement with severe impact (e.g. missing page structure,
  keyboard trap, no accessible name on a primary control).
- SERIOUS — significant barrier; Level A/AA violation with major
  workflow impact (e.g. contrast failure, missing form label, focus
  loss).
- MODERATE — measurable degradation; best-practice or AA issue with
  limited blast radius (e.g. ambiguous link text, minor landmark gap).
- MINOR — polish; does not block task completion.

Automated scans never establish conformance; every finding carries a
``verification_status`` distinguishing automated detection from manual
verification.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

SEVERITIES = ("CRITICAL", "SERIOUS", "MODERATE", "MINOR")
VERIFICATION_STATUSES = (
    "verified-automated",
    "verified-manual",
    "detected-automated",
    "blocked-manual",
    "review",
)

# axe-core impact -> project severity. axe "critical" maps to CRITICAL only
# for rules that block tasks; the per-rule overrides below refine that.
_AXE_IMPACT_SEVERITY = {
    "critical": "SERIOUS",
    "serious": "MODERATE",
    "moderate": "MINOR",
    "minor": "MINOR",
}

# Rules escalated to CRITICAL: Level A failures that remove content or
# operability for AT users.
_CRITICAL_RULES = {
    "aria-hidden-focus",
    "focus-order-semantics",
    "frame-title",
    "html-has-lang",
    "image-alt",
    "input-button-name",
    "label",
    "link-name",
    "marquee",
    "meta-viewport",
    "object-alt",
    "select-name",
    "server-side-image-map",
    "svg-img-alt",
    "td-headers-attr",
    "th-has-data-cells",
    "valid-lang",
}

# Rules de-escalated: best-practice noise, not WCAG failures.
_MINOR_RULES = {
    "region",
    "landmark-one-main",
    "page-has-heading-one",
    "bypass",
    "duplicate-id-aria",
    "aria-prohibited-attr",
    "aria-allowed-attr",
    "empty-heading",
    "empty-table-header",
    "frame-tested",
    "meta-refresh",
    "meta-viewport-large",
    "presentation-role-conflict",
}

# Suggested remediation per axe rule family (owner-agnostic guidance).
_REMEDIATION: dict[str, str] = {
    "color-contrast": (
        "Adjust foreground/background token pair to reach 4.5:1 (3:1 for "
        "large text) in the affected theme; verify both dark and light."
    ),
    "label": (
        "Associate a visible <label for> or aria-label/aria-labelledby with "
        "the control; keep the label text matching the visible wording."
    ),
    "link-name": "Give the link discernible text via aria-label or inner text.",
    "button-name": "Provide an accessible name (aria-label or text content).",
    "image-alt": "Add alt text; use alt=\"\" only for decorative images.",
    "aria-valid-attr-value": "Correct the ARIA attribute value to a permitted token.",
    "aria-required-attr": "Add the ARIA attributes required by the widget role.",
    "aria-required-children": "Restore the required parent/child ARIA structure.",
    "aria-required-parent": "Place the element inside its required ARIA parent.",
    "aria-roles": "Use a supported ARIA role; remove invalid role values.",
    "aria-hidden-focus": "Remove aria-hidden from focusable content or make it unfocusable.",
    "focus-order-semantics": "Fix DOM/tab order so focus follows visual/logical order.",
    "frame-title": "Add a title attribute to the iframe.",
    "html-has-lang": "Set lang on <html>.",
    "landmark-unique": "Ensure landmarks have unique accessible names where multiples exist.",
    "list": "Wrap list items in ul/ol; do not use role=list incorrectly.",
    "listitem": "Place li elements inside ul/ol/menu.",
    "meta-viewport": "Remove user-scalable=no / maximum-scale<2 from the viewport meta.",
    "nested-interactive": "Do not nest interactive controls inside links/buttons.",
    "page-has-heading-one": "Provide exactly one h1 per page view.",
    "region": "Wrap page content in landmarks (main/nav/header) for AT navigation.",
    "scrollable-region-focusable": "Make scrollable regions keyboard-focusable (tabindex=0 + role/label).",
    "select-name": "Give the select an accessible name.",
    "skip-link": "Provide a skip-to-content link targeting the main landmark.",
    "svg-img-alt": "Give informational SVGs role=img + aria-label; hide decorative SVGs.",
    "table-duplicate-name": "Give each data table a unique accessible name.",
    "table-fake-caption": "Use a real <caption> or aria-labelledby for table naming.",
    "td-headers-attr": "Associate data cells with headers via headers/scope attributes.",
    "th-has-data-cells": "Ensure th elements label data cells correctly.",
    "valid-lang": "Use a valid BCP-47 language tag on <html>.",
}

_DEFAULT_REMEDIATION = (
    "Review the axe failure summary, correct the semantics, and re-run "
    "tests/a11y-report.mjs plus a manual keyboard/screen-reader pass."
)


@dataclass
class Finding:
    """One classified accessibility finding."""

    id: str
    page: str
    component: str
    requirement: str
    actual: str
    severity: str
    remediation: str
    verification_status: str
    source: str = "automated"
    owner: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "page": self.page,
            "component": self.component,
            "requirement": self.requirement,
            "actual": self.actual,
            "severity": self.severity,
            "remediation": self.remediation,
            "verification_status": self.verification_status,
            "source": self.source,
            "owner": self.owner,
            "detail": self.detail,
        }


def severity_for_axe(rule_id: str, impact: str | None) -> str:
    """Classify an axe violation into the project severity scale."""
    if rule_id in _CRITICAL_RULES:
        return "CRITICAL"
    if rule_id in _MINOR_RULES:
        return "MINOR"
    return _AXE_IMPACT_SEVERITY.get(impact or "", "MODERATE")


def verification_for_axe() -> str:
    """Automated axe output is detected, not verified."""
    return "detected-automated"


def remediation_for(rule_id: str) -> str:
    for key, text in _REMEDIATION.items():
        if rule_id == key or rule_id.startswith(key):
            return text
    return _DEFAULT_REMEDIATION


def classify_check(check: dict[str, Any], index: int) -> Finding:
    """Classify one runner check record ({area, check, page, ...})."""
    actual = str(check.get("actual", ""))
    severity = {
        "pass": None,
        "review": "MINOR",
        "fail": "SERIOUS",
    }.get(actual)
    detail = check.get("detail")
    status = (
        "verified-automated"
        if actual == "pass"
        else ("review" if actual == "review" else "detected-automated")
    )
    return Finding(
        id=f"CHK-{index:04d}",
        page=str(check.get("page", "")),
        component=str(check.get("component", "")),
        requirement=str(check.get("requirement", "")),
        actual=actual,
        severity=severity or "INFO",
        remediation=(
            "No action required."
            if actual == "pass"
            else _DEFAULT_REMEDIATION
        ),
        verification_status=status,
        source="automated",
        detail={
            **(detail if isinstance(detail, dict) else {}),
            "area": check.get("area"),
            "check": check.get("check"),
        },
    )


def classify_violation(v: dict[str, Any], index: int) -> Finding:
    """Classify one raw axe violation record."""
    rule = str(v.get("rule", "unknown"))
    return Finding(
        id=f"AXE-{index:04d}",
        page=str(v.get("page", "")),
        component=str(v.get("context", "")),
        requirement="; ".join(v.get("wcag") or []) or rule,
        actual=f"{rule}: {v.get('help', '')}".strip(": "),
        severity=severity_for_axe(rule, v.get("impact")),
        remediation=remediation_for(rule),
        verification_status=verification_for_axe(),
        source="axe-core",
        detail={
            "rule": rule,
            "impact": v.get("impact"),
            "nodeCount": v.get("nodeCount"),
            "nodes": v.get("nodes", []),
        },
    )


def classify_manual(m: dict[str, Any], index: int) -> Finding:
    """Classify a documented manual-check record."""
    status = str(m.get("status", "review"))
    severity = {
        "verified-manual": None,
        "verified-automated": None,
        "blocked-manual": "MINOR",
        "review": "MINOR",
    }.get(status, "MINOR")
    return Finding(
        id=f"MAN-{index:04d}",
        page="n/a",
        component=f"area {m.get('area')}",
        requirement=str(m.get("requirement", "")),
        actual=f"{m.get('steps', '')} → {m.get('result', '')}".strip(" →"),
        severity=severity or "INFO",
        remediation=(
            "Schedule the blocked manual verification with the frontend owner."
            if status == "blocked-manual"
            else "No action required."
        ),
        verification_status=status if status in VERIFICATION_STATUSES else "review",
        source="manual",
        detail={"id": m.get("id")},
    )


def build_report(raw: dict[str, Any]) -> dict[str, Any]:
    """Build the classified accessibility report from runner output."""
    findings: list[Finding] = []
    findings.extend(
        classify_violation(v, i) for i, v in enumerate(raw.get("axeViolations", []))
    )
    findings.extend(
        classify_check(c, i) for i, c in enumerate(raw.get("findings", []))
    )
    findings.extend(
        classify_manual(m, i) for i, m in enumerate(raw.get("manual", []))
    )

    counts = dict.fromkeys(SEVERITIES, 0)
    counts["INFO"] = 0
    for f in findings:
        counts[f.severity] = counts.get(f.severity, 0) + 1

    return {
        "schema": "sentinelai-x/a11y-report/1",
        "generated_at": raw.get("generatedAt"),
        "base_url": raw.get("baseURL"),
        "scope": {
            "routes_scanned": raw.get("routesScanned"),
            "themes": raw.get("themes"),
            "axe_tags": raw.get("axeTags"),
        },
        "summary": {
            "axe_violations": len(raw.get("axeViolations", [])),
            "checks": len(raw.get("findings", [])),
            "manual_records": len(raw.get("manual", [])),
            "page_errors": len(raw.get("pageErrors", [])),
            "severity_counts": counts,
            "note": (
                "Automated axe/manual-check results do not establish WCAG "
                "conformance; blocked-manual items remain open."
            ),
        },
        "findings": [f.to_dict() for f in findings],
        "coverage": raw.get("areaCoverage", {}),
    }
