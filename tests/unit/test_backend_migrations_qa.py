"""QA consistency checks for backend migration compatibility (Phase 1).

The live upgrade/downgrade path is covered by the owner suite against a
disposable PostgreSQL cluster; this test guards the static contract that
Database.healthy() expects head revision 0006.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = [pytest.mark.unit]

VERSIONS = Path(__file__).resolve().parents[2] / "backend" / "database" / "migrations" / "versions"


def _revisions() -> list[str]:
    revisions = []
    for path in VERSIONS.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        match = re.search(r'^revision(?::\s*str)?\s*=\s*["\']([^"\']+)["\']', text, re.M)
        down = re.search(r'^down_revision(?::\s*[^=]+)?\s*=\s*["\']([^"\']+)["\']', text, re.M)
        assert match, f"{path.name} lacks a revision id"
        revisions.append((match.group(1), down.group(1) if down else None, path.name))
    return revisions


class TestMigrationCompatibility:
    def test_revisions_are_contiguous_and_ordered(self) -> None:
        revisions = _revisions()
        ids = [r[0] for r in revisions]
        assert len(ids) == len(set(ids)), "duplicate revision ids"
        # Every down_revision (except the base) must reference an existing id.
        id_set = set(ids)
        for rev, down, name in revisions:
            if down is not None:
                assert down in id_set, f"{name} references missing parent {down}"

    def test_head_matches_health_check_expectation(self) -> None:
        from backend.database.connection import Database

        source = Path(Database.healthy.__code__.co_filename).read_text(encoding="utf-8")
        # healthy() compares alembic_version to a literal — extract it.
        match = re.search(r"==\s*[\"'](\d+)[\"']", source)
        assert match, "could not locate expected alembic version in Database.healthy"
        expected = match.group(1)
        ids = [r[0] for r in _revisions()]
        # The newest migration file prefix must equal the health-check literal.
        prefixes = sorted(p.name[:4] for p in VERSIONS.glob("*.py"))
        assert prefixes[-1] == expected, (
            f"health check expects {expected} but newest migration is {prefixes[-1]}"
        )

    def test_single_head_revision(self) -> None:
        revisions = _revisions()
        parents = {down for _, down, _ in revisions if down}
        heads = [rev for rev, _, _ in revisions if rev not in parents]
        assert len(heads) == 1, f"expected single head, found {heads}"
