"""Dependency inventory for SentinelAI X supply-chain validation.

Collects, without installing or executing anything:

- Python requirements manifests (all ``requirements*.txt``)
- Frontend ``package.json`` direct deps + ``package-lock.json`` tree
  (direct vs transitive)
- Dockerfile ``FROM`` base images
- GitHub Actions ``uses:`` references
- ML model artifact registries/manifests

Everything here is static parsing — no network, no downloads.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

_REQ_SPEC = re.compile(
    r"^(?P<name>[A-Za-z0-9][A-Za-z0-9._\-]*(?:\[[^\]]+\])?)"
    r"(?P<spec>[^;#]*)"
)
_FROM = re.compile(r"^\s*FROM\s+(?:--platform=\S+\s+)?(\S+)(?:\s+AS\s+(\S+))?", re.IGNORECASE)
_USES = re.compile(r"^\s*-?\s*uses:\s*([^\s#]+)")


@dataclass(frozen=True)
class PySpec:
    name: str
    specifier: str
    pinned: bool
    manifest: str


@dataclass(frozen=True)
class NpmDep:
    name: str
    spec: str
    direct: bool
    dev: bool
    resolved_version: str | None


@dataclass(frozen=True)
class DockerBase:
    image: str
    dockerfile: str
    stage: str
    digest_pinned: bool


@dataclass(frozen=True)
class GHAUse:
    ref: str
    workflow: str
    sha_pinned: bool


@dataclass(frozen=True)
class ModelArtifact:
    path: str
    kind: str
    detail: str = ""


@dataclass
class Inventory:
    python_specs: list[PySpec] = field(default_factory=list)
    npm_deps: list[NpmDep] = field(default_factory=list)
    docker_bases: list[DockerBase] = field(default_factory=list)
    gha_uses: list[GHAUse] = field(default_factory=list)
    model_artifacts: list[ModelArtifact] = field(default_factory=list)
    manifests: list[str] = field(default_factory=list)


def _iter_requirement_files() -> list[Path]:
    bases = ("backend", "security", "ml_engine", "knowledge_security", "digital_twin", ".")
    files = [
        p
        for base in bases
        if (d := ROOT / base).is_dir()
        for p in sorted(d.glob("requirements*.txt"))
    ]
    # de-duplicate ("." scan covers root requirements.txt only)
    return list(dict.fromkeys(files))


def parse_requirements(path: Path) -> list[PySpec]:
    rel = path.relative_to(ROOT).as_posix()
    specs = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", "-")):
            continue  # comments, -r/-c includes handled at manifest level
        m = _REQ_SPEC.match(line)
        if not m:
            continue
        name = m.group("name")
        spec = m.group("spec").strip()
        # name may carry extras like SQLAlchemy[asyncio]
        base = name.split("[", 1)[0]
        pinned = bool(re.match(r"^==\s*[^,\s]+$", spec))
        specs.append(PySpec(name=base, specifier=spec or "(unpinned)", pinned=pinned, manifest=rel))
    return specs


def python_inventory() -> tuple[list[PySpec], list[str]]:
    specs, manifests = [], []
    for p in _iter_requirement_files():
        manifests.append(p.relative_to(ROOT).as_posix())
        specs.extend(parse_requirements(p))
    return specs, manifests


def npm_inventory() -> list[NpmDep]:
    pkg_path = ROOT / "frontend" / "package.json"
    lock_path = ROOT / "frontend" / "package-lock.json"
    if not pkg_path.exists():
        return []
    pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
    deps: list[NpmDep] = []
    direct_names: set[str] = set()
    for section, dev in (("dependencies", False), ("devDependencies", True)):
        for name, spec in (pkg.get(section) or {}).items():
            direct_names.add(name)
            deps.append(NpmDep(name=name, spec=spec, direct=True, dev=dev, resolved_version=None))
    # lockfile v2/v3 "packages" map gives resolved versions + transitive set
    resolved: dict[str, str] = {}
    if lock_path.exists():
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
        for key, meta in (lock.get("packages") or {}).items():
            if not key.startswith("node_modules/"):
                continue
            # top-level name is everything after last node_modules/
            name = key.rsplit("node_modules/", 1)[1]
            if name not in resolved and meta.get("version"):
                resolved[name] = meta["version"]
    out = [
        NpmDep(
            name=d.name,
            spec=d.spec,
            direct=d.direct,
            dev=d.dev,
            resolved_version=resolved.get(d.name),
        )
        for d in deps
    ]
    transitive = sorted(set(resolved) - direct_names)
    out += [
        NpmDep(
            name=name, spec="(transitive)", direct=False, dev=False, resolved_version=resolved[name]
        )
        for name in transitive
    ]
    return out


def docker_inventory() -> list[DockerBase]:
    bases = []
    for df in sorted(ROOT.rglob("Dockerfile")):
        if "node_modules" in df.parts or ".worktrees" in df.parts:
            continue
        rel = df.relative_to(ROOT).as_posix()
        lines = df.read_text(encoding="utf-8", errors="replace").splitlines()
        # stage aliases so `FROM base` isn't counted as an external image
        stage_names = {
            m.group(2).lower() for line in lines if (m := _FROM.match(line)) and m.group(2)
        }
        for line in lines:
            m = _FROM.match(line)
            if not m:
                continue
            image = m.group(1)
            if image.lower() in stage_names:
                continue  # internal stage reference, not a base image
            digest = "@sha256:" in image
            bases.append(DockerBase(image=image, dockerfile=rel, stage=image, digest_pinned=digest))
    return bases


def gha_inventory() -> list[GHAUse]:
    uses = []
    wf_dir = ROOT / ".github" / "workflows"
    if not wf_dir.is_dir():
        return uses
    for wf in sorted(wf_dir.glob("*.y*ml")):
        for line in wf.read_text(encoding="utf-8", errors="replace").splitlines():
            m = _USES.match(line)
            if m:
                ref = m.group(1).strip()
                uses.append(
                    GHAUse(
                        ref=ref,
                        workflow=wf.name,
                        sha_pinned=bool(re.search(r"@[0-9a-f]{40}$", ref)),
                    )
                )
    return uses


def model_artifact_inventory() -> list[ModelArtifact]:
    arts = []
    models = ROOT / "ml_engine" / "models"
    if models.is_dir():
        for p in sorted(models.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(ROOT).as_posix()
            if p.suffix in {".pkl", ".joblib", ".pt", ".pth", ".onnx", ".safetensors", ".bin"}:
                arts.append(ModelArtifact(path=rel, kind="weights"))
            elif p.name in {"registry.json", "transformer_registry.json"}:
                arts.append(ModelArtifact(path=rel, kind="registry"))
            elif p.suffix == ".json" and "configs" in rel:
                arts.append(ModelArtifact(path=rel, kind="config"))
    return arts


def build_inventory() -> Inventory:
    specs, manifests = python_inventory()
    return Inventory(
        python_specs=specs,
        npm_deps=npm_inventory(),
        docker_bases=docker_inventory(),
        gha_uses=gha_inventory(),
        model_artifacts=model_artifact_inventory(),
        manifests=manifests,
    )
