"""CycloneDX 1.5 SBOM generation from the static inventory.

Produces ``docs/developer/sbom.cdx.json`` — a CycloneDX-format document
assembled by this script (not by an external SBOM tool; the tool-based
alternatives are recorded as unavailable in the report). Component
licenses are populated from installed-package metadata where the package
is importable in this environment; otherwise ``licenses`` is omitted and
the component is marked in ``properties`` as license-unverified.
"""

from __future__ import annotations

import importlib.metadata
import json
from datetime import UTC, datetime
from pathlib import Path

from tests.supply_chain.inventory import Inventory

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "developer" / "sbom.cdx.json"


def _license_for(dist_name: str) -> str | None:
    try:
        meta = importlib.metadata.metadata(dist_name)
    except importlib.metadata.PackageNotFoundError:
        return None
    lic = meta.get("License-Expression") or meta.get("License") or ""
    lic = lic.strip().splitlines()[0].strip() if lic else ""
    return lic or None


def _component(name: str, version: str, ptype: str, source: str, scope: str = "required") -> dict:
    lic = _license_for(name)
    comp = {
        "type": ptype,
        "name": name,
        "version": version,
        "scope": scope,
        "purl": _purl(name, version, ptype),
        "properties": [{"name": "sentinelai:source", "value": source}],
    }
    if lic:
        comp["licenses"] = [{"license": {"name": lic}}]
    else:
        comp["properties"].append({"name": "sentinelai:license", "value": "unverified"})
    return comp


def _purl(name: str, version: str, ptype: str) -> str:
    if ptype == "library" and name and version:
        return f"pkg:pypi/{name.lower().replace('_', '-')}@{version}"
    if ptype == "application":
        return f"pkg:npm/{name}@{version}"
    if ptype == "container":
        return f"pkg:docker/{name}"
    return ""


def build_sbom(inv: Inventory) -> dict:
    components = []
    seen = set()
    for spec in inv.python_specs:
        key = ("pypi", spec.name.lower(), spec.manifest)
        if key in seen:
            continue
        seen.add(key)
        # specifier like "==1.2.3" or ">=1.0,<2" — record raw spec
        version = spec.specifier.lstrip("=<>~! ")
        comp = _component(spec.name, version.split(",")[0].strip(), "library", spec.manifest)
        comp["properties"].append({"name": "sentinelai:specifier", "value": spec.specifier})
        components.append(comp)

    for dep in inv.npm_deps:
        key = ("npm", dep.name, dep.dev)
        if key in seen:
            continue
        seen.add(key)
        components.append(
            _component(
                dep.name,
                dep.resolved_version or dep.spec,
                "application",
                "frontend/package-lock.json",
                scope="excluded" if dep.dev else "required",
            )
        )

    components += [
        {
            "type": "container",
            "name": base.image,
            "scope": "required",
            "purl": _purl(base.image, "", "container"),
            "properties": [
                {"name": "sentinelai:source", "value": base.dockerfile},
                {"name": "sentinelai:digest-pinned", "value": str(base.digest_pinned).lower()},
            ],
        }
        for base in inv.docker_bases
    ]

    components += [
        {
            "type": "application",
            "name": use.ref.split("@", 1)[0],
            "version": use.ref.rsplit("@", 1)[-1],
            "scope": "excluded",
            "properties": [
                {"name": "sentinelai:source", "value": use.workflow},
                {"name": "sentinelai:sha-pinned", "value": str(use.sha_pinned).lower()},
            ],
        }
        for use in inv.gha_uses
    ]

    components += [
        {
            "type": "data",
            "name": art.path,
            "scope": "required",
            "properties": [
                {"name": "sentinelai:artifact-kind", "value": art.kind},
            ],
        }
        for art in inv.model_artifacts
    ]

    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": "urn:uuid:00000000-0000-0000-0000-000000000000",
        "version": 1,
        "metadata": {
            "timestamp": datetime.now(UTC).isoformat(),
            "tools": [
                {
                    "vendor": "SentinelAI X QA",
                    "name": "tests/supply_chain/sbom.py",
                    "version": "1.0.0",
                }
            ],
            "component": {
                "type": "application",
                "name": "sentinelai-x",
                "version": "0.1.0",
            },
        },
        "components": components,
    }


def write_sbom(inv: Inventory, out: Path = OUT) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(build_sbom(inv), indent=2) + "\n", encoding="utf-8")
    return out
