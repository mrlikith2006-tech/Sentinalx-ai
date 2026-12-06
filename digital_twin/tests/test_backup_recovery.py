import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from digital_twin.api.backup_recovery import (
    BackupItem,
    apply_retention,
    create_backup,
    restore_backup,
    verify_backup,
)


def _make_source(root: Path, name: str = "fake-db") -> Path:
    src = root / name
    src.mkdir(parents=True)
    (src / "data.bin").write_bytes(b"synthetic-db-content-v1")
    (src / "meta.json").write_text('{"rows": 3}')
    return src


def _items(src: Path) -> list[BackupItem]:
    return [BackupItem(name="dev-db", kind="filesystem", path=src,
                       retention_days=14, contains_pii=True,
                       encryption_required=True)]


def test_create_backup_and_manifest(tmp_path):
    src = _make_source(tmp_path / "src")
    res = create_backup(_items(src), tmp_path / "backups")
    assert res.ok if hasattr(res, "ok") else not res.failures
    manifest = json.loads(
        (res.destination / "backup-manifest.json").read_text())
    assert manifest["items"][0]["name"] == "dev-db"
    assert manifest["items"][0]["sha256"].startswith("sha256:")
    assert "credentials" in manifest
    assert manifest["credentials"].startswith("none")


def test_verify_detects_tampering(tmp_path):
    src = _make_source(tmp_path / "src")
    res = create_backup(_items(src), tmp_path / "backups")
    assert verify_backup(res.destination)["ok"]
    (res.destination / "dev-db" / "data" / "data.bin").write_bytes(b"EVIL")
    v = verify_backup(res.destination)
    assert not v["ok"]
    assert any(not c["ok"] for c in v["items"])


def test_restore_requires_approval(tmp_path):
    src = _make_source(tmp_path / "src")
    res = create_backup(_items(src), tmp_path / "backups")
    out = restore_backup(res.destination, tmp_path / "restored")
    assert not out["ok"] and "approval" in out["error"]


def test_restore_refuses_nonempty_target(tmp_path):
    src = _make_source(tmp_path / "src")
    res = create_backup(_items(src), tmp_path / "backups")
    target = tmp_path / "occupied"
    target.mkdir()
    (target / "existing.txt").write_text("user data")
    out = restore_backup(res.destination, target, approve=True)
    assert not out["ok"] and "non-empty" in out["error"]
    # user file untouched
    assert (target / "existing.txt").read_text() == "user data"


def test_isolated_restore_and_integrity(tmp_path):
    src = _make_source(tmp_path / "src")
    res = create_backup(_items(src), tmp_path / "backups")
    target = tmp_path / "isolated-restore"
    out = restore_backup(res.destination, target, approve=True)
    assert out["ok"]
    assert out["restored"] == ["dev-db"]
    assert out["rto_ms"] >= 0
    assert all(p["ok"] for p in out["post_restore_integrity"])
    assert (target / "dev-db" / "data" / "data.bin").read_bytes() == \
        b"synthetic-db-content-v1"


def test_retention_pruning(tmp_path):
    src = _make_source(tmp_path / "src")
    root = tmp_path / "backups"
    res = create_backup(_items(src), root)
    # artificially age the manifest beyond retention
    mpath = res.destination / "backup-manifest.json"
    m = json.loads(mpath.read_text())
    m["created_at"] = (datetime.now(UTC) - timedelta(days=30)).isoformat()
    mpath.write_text(json.dumps(m))
    removed = apply_retention(root)
    assert res.backup_id in removed
    assert not res.destination.exists()


def test_missing_source_recorded_not_silent(tmp_path):
    res = create_backup(
        [BackupItem(name="ghost", kind="filesystem",
                    path=tmp_path / "nope", retention_days=7)],
        tmp_path / "backups")
    assert any("ghost" in f for f in res.failures)
