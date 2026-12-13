"""Helpers for quality-gate result reporting.

CI jobs call :func:`write_result` to drop a small JSON file per gate into
``results/gates/``; ``release_gates.py evaluate`` collects them into the
consolidated quality-gate report. Keeping results as artifacts (instead of
parsing job logs) makes the gate states explicit and auditable.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = ROOT / "results" / "gates"

STATUSES = {"success", "failure", "skipped"}


def write_result(
    gate_id: str,
    status: str,
    actual=None,
    target=None,
    detail: str = "",
    out_dir: Path = DEFAULT_OUT,
    **extra,
) -> Path:
    """Write ``<gate_id>.json`` describing one gate observation.

    ``extra`` fields (e.g. ``coverage_json``) are merged into the payload.
    """
    if status not in STATUSES:
        raise ValueError(f"status must be one of {sorted(STATUSES)}")
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "gate": gate_id,
        "status": status,
        "actual": actual,
        "target": target,
        "detail": detail,
        "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
        **extra,
    }
    path = out_dir / f"{gate_id}.json"
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gate", required=True)
    ap.add_argument("--status", required=True, choices=sorted(STATUSES))
    ap.add_argument("--actual", default=None)
    ap.add_argument("--target", default=None)
    ap.add_argument("--detail", default="")
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--extra", action="append", default=[],
                    metavar="KEY=VALUE",
                    help="additional payload fields, e.g. --extra coverage_json=results/cov.json")
    args = ap.parse_args()
    extra = {}
    for item in args.extra:
        key, _, value = item.partition("=")
        extra[key] = value
    path = write_result(
        args.gate, args.status, args.actual, args.target, args.detail, args.out_dir,
        **extra,
    )
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
