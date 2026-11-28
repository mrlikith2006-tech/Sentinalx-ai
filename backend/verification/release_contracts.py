"""Check the original v1 manifest alongside the non-contract release report."""

from backend.contracts.v1.validate import HERE, fingerprints, read, validate_examples

REPORT = "docs/agent_handoffs/PHASE_1_COMPLETION_REPORT.md"


def main() -> None:
    count = validate_examples()
    manifest = read(HERE / "freeze.json")
    expected = manifest["sha256_lf_utf8"]
    actual = fingerprints()
    if manifest["version"] != "1.0.0" or manifest["state"] != "frozen":
        raise ValueError("Unexpected contract release")
    if REPORT in expected or REPORT not in actual:
        raise ValueError("Unexpected completion report membership")
    del actual[REPORT]
    if actual != expected:
        raise ValueError("Frozen contract content or file membership changed")
    print(f"{len(expected)} frozen files, {count} synthetic exchanges and three exports verified")


if __name__ == "__main__":
    main()
