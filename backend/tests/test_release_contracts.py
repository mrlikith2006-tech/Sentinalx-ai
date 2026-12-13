from pathlib import Path
from shutil import copytree

import pytest

from backend.verification import release_contracts as release


@pytest.mark.parametrize("change", ["wire", "missing", "extra", "publication", "archive"])
def test_freeze_rejects_unapproved_changes(change: str, tmp_path: Path, monkeypatch):
    files = release.fingerprints()
    if change == "wire":
        files["backend/contracts/openapi.yaml"] = "changed"
    elif change == "missing":
        del files["backend/contracts/events.json"]
    elif change == "extra":
        files["docs/agent_handoffs/unreviewed.md"] = "new"
    elif change == "publication":
        files["docs/agent_handoffs/phase_06_opencode.md"] = "changed"
    else:
        copytree(release.VERIFICATION, tmp_path, dirs_exist_ok=True)
        (tmp_path / "v1_handoffs/phase_06_opencode.md").write_text("changed", encoding="utf-8")
        monkeypatch.setattr(release, "VERIFICATION", tmp_path)
    monkeypatch.setattr(release, "fingerprints", lambda: files)
    with pytest.raises(ValueError, match="Missing, unexpected or changed"):
        release.main()
