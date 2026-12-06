"""Backup/recovery library — synthetic-data validated (Phase 5 owned).

Implements the inventory/policy from ``infrastructure/backup/backup.yaml``
for filesystem items, plus manifest-based integrity verification, versioning,
retention pruning and approval-gated restore. Database/snapshot items are
executed by ``scripts/backup.sh`` using established tooling (pg_dump,
redis RDB, qdrant snapshot API); this module handles manifests, hashing,
verification and safe restore for ALL item kinds uniformly.

Safety invariants:
- Restore NEVER overwrites unless ``approve=True`` AND target absent/empty
  or ``allow_overwrite=True`` explicitly passed by a human operator.
- Manifests contain paths, sizes, sha256, timestamps — NO credentials.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

MANIFEST_NAME = "backup-manifest.json"
MANIFEST_VERSION = "1.0.0"


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return "sha256:" + h.hexdigest()


def _hash_dir(path: Path) -> str:
    """Deterministic digest over relative paths + file hashes."""
    h = hashlib.sha256()
    for p in sorted(path.rglob("*")):
        if p.is_file() and p.name != MANIFEST_NAME:
            h.update(p.relative_to(path).as_posix().encode())
            h.update(_sha256_file(p).encode())
    return "sha256:" + h.hexdigest()


@dataclass(frozen=True)
class BackupItem:
    name: str
    kind: str                       # filesystem | postgres | redis | qdrant | mlflow
    path: Path | None = None        # filesystem source
    retention_days: int = 90
    encryption_required: bool = False
    contains_pii: bool = False


@dataclass
class BackupResult:
    backup_id: str
    destination: Path
    items: list[dict[str, Any]] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)
    created_at: str = ""
    total_bytes: int = 0
    duration_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "backup_id": self.backup_id,
            "destination": str(self.destination),
            "created_at": self.created_at,
            "total_bytes": self.total_bytes,
            "duration_ms": self.duration_ms,
            "items": self.items,
            "failures": self.failures,
            "ok": not self.failures,
        }


def _backup_id() -> str:
    return datetime.now(UTC).strftime("backup-%Y%m%dT%H%M%SZ")


def create_backup(
    items: list[BackupItem],
    backup_root: str | Path,
    *,
    version: int = 1,
) -> BackupResult:
    """Create a versioned backup set. Filesystem items are copied;
    non-filesystem items must already have produced their artifact file
    under ``<root>/<item.name>/`` by scripts/backup.sh — this function
    then hashes whatever is present."""
    start = time.perf_counter()
    backup_id = _backup_id()
    dest = Path(backup_root) / backup_id
    dest.mkdir(parents=True, exist_ok=False)
    result = BackupResult(backup_id=backup_id, destination=dest,
                          created_at=_utc_now())

    for item in items:
        item_dir = dest / item.name
        try:
            if item.kind == "filesystem":
                if item.path is None or not Path(item.path).exists():
                    result.failures.append(f"{item.name}: source missing")
                    continue
                item_dir.mkdir(parents=True, exist_ok=True)
                src = Path(item.path)
                if src.is_dir():
                    shutil.copytree(src, item_dir / "data", dirs_exist_ok=True)
                    digest = _hash_dir(item_dir / "data")
                    size = sum(f.stat().st_size
                               for f in (item_dir / "data").rglob("*") if f.is_file())
                else:
                    shutil.copy2(src, item_dir / "data")
                    digest = _sha256_file(item_dir / "data")
                    size = (item_dir / "data").stat().st_size
            else:
                # artifact produced externally (dump file, snapshot, etc.)
                item_dir.mkdir(parents=True, exist_ok=True)
                payload = item_dir / "data"
                if not payload.exists():
                    result.failures.append(
                        f"{item.name}: no artifact produced by backup script")
                    continue
                digest = (_hash_dir(payload) if payload.is_dir()
                          else _sha256_file(payload))
                size = (sum(f.stat().st_size for f in payload.rglob("*") if f.is_file())
                        if payload.is_dir() else payload.stat().st_size)
            result.items.append({
                "name": item.name, "kind": item.kind, "version": version,
                "sha256": digest, "size_bytes": size,
                "retention_days": item.retention_days,
                "encryption_required": item.encryption_required,
                "contains_pii": item.contains_pii,
                "backed_up_at": _utc_now(),
            })
            result.total_bytes += size
        except Exception as exc:
            result.failures.append(f"{item.name}: {type(exc).__name__}: {exc}")

    manifest = {
        "manifest_version": MANIFEST_VERSION,
        "backup_id": backup_id,
        "created_at": result.created_at,
        "version": version,
        "tool": "sentinelai-x-backup/1.0",
        "items": result.items,
        "failures": result.failures,
        "credentials": "none — secrets resolved at runtime, never stored",
    }
    (dest / MANIFEST_NAME).write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result.duration_ms = (time.perf_counter() - start) * 1000
    return result


def verify_backup(backup_dir: str | Path) -> dict[str, Any]:
    """Recompute hashes for every item; report integrity per item."""
    root = Path(backup_dir)
    manifest_path = root / MANIFEST_NAME
    if not manifest_path.exists():
        return {"ok": False, "error": "manifest missing"}
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    checks = []
    for item in manifest.get("items", []):
        payload = root / item["name"] / "data"
        if not payload.exists():
            checks.append({"name": item["name"], "ok": False,
                           "error": "payload missing"})
            continue
        digest = (_hash_dir(payload) if payload.is_dir()
                  else _sha256_file(payload))
        checks.append({"name": item["name"], "ok": digest == item["sha256"],
                       "expected": item["sha256"], "actual": digest})
    ok = all(c["ok"] for c in checks) and not manifest.get("failures")
    return {"ok": ok, "backup_id": manifest["backup_id"],
            "checked_at": _utc_now(), "items": checks,
            "manifest_failures": manifest.get("failures", [])}


def apply_retention(backup_root: str | Path, *,
                    now: datetime | None = None) -> list[str]:
    """Delete backup sets older than their items' retention (min across
    items). Returns deleted backup_ids. Destructive but scoped to
    backup_root only."""
    root = Path(backup_root)
    if not root.exists():
        return []
    now = now or datetime.now(UTC)
    removed = []
    for bdir in sorted(root.iterdir()):
        mpath = bdir / MANIFEST_NAME
        if not mpath.exists():
            continue
        manifest = json.loads(mpath.read_text(encoding="utf-8"))
        ret = min((i.get("retention_days", 90)
                   for i in manifest.get("items", [])), default=90)
        created = datetime.fromisoformat(manifest["created_at"])
        age_days = (now - created).days
        if age_days > ret:
            shutil.rmtree(bdir)
            removed.append(manifest["backup_id"])
    return removed


def restore_backup(
    backup_dir: str | Path,
    target_dir: str | Path,
    *,
    approve: bool = False,
    allow_overwrite: bool = False,
    verify_first: bool = True,
) -> dict[str, Any]:
    """Restore a backup set into ``target_dir``.

    Safety gates (ALL required to proceed):
    - ``approve=True`` — explicit human approval flag.
    - Target must not exist, be empty, or ``allow_overwrite=True``.
    - ``verify_first`` integrity check must pass.
    """
    if not approve:
        return {"ok": False, "error": "restore requires explicit approval "
                "(approve=True); destructive ops are never automatic"}
    target = Path(target_dir)
    if target.exists() and any(target.iterdir()) and not allow_overwrite:
        return {"ok": False, "error": "target non-empty; pass "
                "allow_overwrite=True to replace (human decision)"}
    if verify_first:
        v = verify_backup(backup_dir)
        if not v["ok"]:
            return {"ok": False, "error": "integrity verification failed",
                    "verification": v}
    start = time.perf_counter()
    root = Path(backup_dir)
    manifest = json.loads((root / MANIFEST_NAME).read_text(encoding="utf-8"))
    restored = []
    for item in manifest.get("items", []):
        payload = root / item["name"] / "data"
        dest = target / item["name"]
        dest.mkdir(parents=True, exist_ok=True)
        if payload.is_dir():
            shutil.copytree(payload, dest / "data", dirs_exist_ok=True)
        else:
            shutil.copy2(payload, dest / "data")
        restored.append(item["name"])
    rto_ms = (time.perf_counter() - start) * 1000
    # post-restore integrity: re-hash restored payloads
    post = []
    for item in manifest.get("items", []):
        payload = target / item["name"] / "data"
        digest = (_hash_dir(payload) if payload.is_dir()
                  else _sha256_file(payload))
        post.append({"name": item["name"], "ok": digest == item["sha256"]})
    return {
        "ok": all(p["ok"] for p in post),
        "restored": restored,
        "rto_ms": rto_ms,
        "post_restore_integrity": post,
        "note": "filesystem payloads restored; db/snapshot items require "
                "their native tooling (see scripts/restore.sh)",
    }
