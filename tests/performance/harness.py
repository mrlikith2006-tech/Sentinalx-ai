"""Environment capture, baseline storage and comparability rules.

Baselines live in ``tests/performance/baselines/<bench-id>.json`` and are
always marked ``provisional: true`` until validated against recorded
hardware. Results are only comparable when benchmark id, profile, OS and
Python version match — and CPU count differences downgrade the verdict
to "low comparability" rather than silently comparing.
"""

from __future__ import annotations

import json
import os
import platform
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASELINES = Path(__file__).parent / "baselines"
RESULTS = Path(__file__).parent / "results"


def capture_environment() -> dict:
    """Actual hardware/environment metadata — never assumed."""
    env = {
        "os": f"{platform.system()} {platform.release()} {platform.machine()}",
        "python": platform.python_version(),
        "cpu_count": os.cpu_count(),
        "platform": platform.platform(),
        "hostname_class": "local" if platform.node() else "unknown",
        "gpu": "unavailable",
    }
    try:
        import torch

        if torch.cuda.is_available():
            env["gpu"] = torch.cuda.get_device_name(0)
    except ImportError:
        pass  # torch absent — recorded as unavailable
    return env


def comparable(result_env: dict, baseline_env: dict) -> tuple[bool, str]:
    """Whether two measurements are sufficiently comparable.

    Returns (comparable, reason). CPU-count differences do not make the
    comparison meaningless but downgrade confidence — callers should
    surface the reason.
    """
    for key in ("os", "python"):
        a = str(result_env.get(key, "")).split()[0]
        b = str(baseline_env.get(key, "")).split()[0]
        if key == "python":
            a, b = a.rsplit(".", 1)[0], b.rsplit(".", 1)[0]
        if a != b:
            return False, f"{key} differs: {result_env.get(key)} vs {baseline_env.get(key)}"
    ca, cb = result_env.get("cpu_count"), baseline_env.get("cpu_count")
    if ca and cb and ca != cb:
        return True, f"low comparability: cpu_count {ca} vs {cb}"
    return True, "comparable"


def baseline_path(bench_id: str) -> Path:
    return BASELINES / f"{bench_id}.json"


def latest_result(bench_id: str) -> Path | None:
    files = sorted(RESULTS.glob(f"{bench_id}-*.json"))
    return files[-1] if files else None


def save_baseline(bench_id: str, result: dict, spec_notes: str = "") -> Path:
    """Store a result as the provisional baseline for a benchmark."""
    BASELINES.mkdir(parents=True, exist_ok=True)
    payload = {
        "benchmark": bench_id,
        "provisional": True,
        "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "environment": result.get("environment", {}),
        "profile": result.get("profile"),
        "notes": spec_notes or "provisional baseline — validate on target hardware",
        "result": result,
    }
    path = baseline_path(bench_id)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def load_baseline(bench_id: str) -> dict | None:
    path = baseline_path(bench_id)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def write_result(bench_id: str, payload: dict) -> Path:
    RESULTS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = RESULTS / f"{bench_id}-{stamp}.json"
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path
