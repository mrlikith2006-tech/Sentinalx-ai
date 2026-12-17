"""Verify v1 normative bytes and the reviewed post-freeze handoff publications."""
from hashlib import sha256
from pathlib import Path

from backend.contracts.v1.validate import HERE, fingerprints, read, validate_examples

VERIFICATION = Path(__file__).resolve().parent
FREEZE_SHA256 = "1f35b01958c78f40d3a4944a090e51b04865c8984702d6c8f1a63b39e35e829c"


def digest(path: Path) -> str:
    return sha256(path.read_text(encoding="utf-8").encode()).hexdigest()


def check_files(actual: dict[str, str], expected: dict[str, str]) -> None:
    for name in sorted(actual.keys() | expected.keys()):
        if actual.get(name) != expected.get(name):
            raise ValueError(f"Missing, unexpected or changed release file: {name}")


def main() -> None:
    manifest = HERE / "freeze.json"
    if digest(manifest) != FREEZE_SHA256:
        raise ValueError("Original v1.0.0 freeze manifest changed")

    frozen = read(manifest)["sha256_lf_utf8"]
    publications = read(VERIFICATION / "phase7_handoff_hashes.json")
    handoffs = Path("docs/agent_handoffs")
    if any(Path(name).parent != handoffs for name in publications):
        raise ValueError("Handoff publication outside its directory")

    # An updated owner handoff has two independently verified versions.
    # Its normative copy still has to match the original release digest.
    archive = VERIFICATION / "v1_handoffs"
    originals = {Path(name).name: frozen[name] for name in frozen.keys() & publications.keys()}
    check_files({p.name: digest(p) for p in archive.iterdir() if p.is_file()}, originals)
    check_files(fingerprints(), frozen | publications)
    count = validate_examples()
    print(f"{len(frozen)} frozen files, {count} synthetic exchanges and three exports verified")


if __name__ == "__main__":
    main()
