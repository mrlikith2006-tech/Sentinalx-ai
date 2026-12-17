"""Lightweight-profile startup smoke test for SentinelAI X (Phase 8, Prompt 22).

Starts the services that run without Docker (backend gateway, digital twin, and
optionally the frontend dev server) on loopback ports, then probes health,
readiness, fail-closed behaviour and the WebSocket upgrade. It shuts each
service down gracefully and restarts the backend once to check restart
behaviour. It records actual timings, HTTP statuses and redacted log tails.

This is NOT the complete integrated platform: PostgreSQL, Redis, Qdrant,
NGINX, Prometheus/Grafana/Alertmanager and MLflow are not started. Every
dependency that is not started is reported as NOT_RUN, never as healthy.

Usage (from the repository root):
    python integration/smoke_tests/lightweight_smoke.py \
        [--backend-python PATH] [--twin-python PATH] [--with-frontend]
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
RESULTS = Path(__file__).resolve().parent / "results"
HOST = "127.0.0.1"
REDACT = re.compile(
    r"(?i)(authorization|cookie|token|secret|password|api[_-]?key)(\"?\s*[:=]\s*)(\"?)[^\s\",]+"
)


@dataclass
class Probe:
    name: str
    method: str
    url: str
    status: int | None
    ok: bool
    expectation: str
    detail: str = ""


@dataclass
class ServiceResult:
    name: str
    command: list[str]
    port: int
    started: bool = False
    startup_seconds: float | None = None
    shutdown_seconds: float | None = None
    exit_code: int | None = None
    probes: list[Probe] = field(default_factory=list)
    log_tail: list[str] = field(default_factory=list)
    error: str = ""


def redact(line: str) -> str:
    return REDACT.sub(lambda m: f"{m.group(1)}{m.group(2)}{m.group(3)}[REDACTED]", line)


def http(method: str, url: str, body: bytes | None = None, headers: dict[str, str] | None = None,
         timeout: float = 5.0) -> tuple[int | None, str]:
    request = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read(2048).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(2048).decode("utf-8", "replace")
    except (urllib.error.URLError, OSError) as exc:
        return None, type(exc).__name__


def ws_upgrade_status(port: int, path: str) -> tuple[int | None, str]:
    """Send a bare RFC 6455 upgrade without credentials; return the HTTP status."""
    key = base64.b64encode(os.urandom(16)).decode()
    request = (f"GET {path} HTTP/1.1\r\nHost: {HOST}:{port}\r\nUpgrade: websocket\r\n"
               f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
               f"Origin: http://{HOST}:{port}\r\n\r\n")
    try:
        with socket.create_connection((HOST, port), timeout=5) as sock:
            sock.sendall(request.encode())
            head = sock.recv(1024).decode("latin-1", "replace").split("\r\n", 1)[0]
        parts = head.split()
        return (int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None), head
    except OSError as exc:
        return None, type(exc).__name__


def port_free(port: int) -> bool:
    with socket.socket() as sock:
        return sock.connect_ex((HOST, port)) != 0


def start(result: ServiceResult, env: dict[str, str], ready_url: str, log_path: Path,
          deadline_s: float, cwd: Path = REPO) -> subprocess.Popen | None:
    if not port_free(result.port):
        result.error = f"port {result.port} already in use; refusing to probe a foreign process"
        return None
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    log = log_path.open("w", encoding="utf-8")
    t0 = time.monotonic()
    proc = subprocess.Popen(result.command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT,
                            creationflags=flags, start_new_session=os.name != "nt")
    while time.monotonic() - t0 < deadline_s:
        if proc.poll() is not None:
            result.error = f"process exited during startup with code {proc.returncode}"
            return None
        status, _ = http("GET", ready_url, timeout=2)
        if status == 200:
            result.started = True
            result.startup_seconds = round(time.monotonic() - t0, 2)
            return proc
        time.sleep(0.5)
    result.error = f"not ready within {deadline_s}s"
    return proc


def stop(result: ServiceResult, proc: subprocess.Popen | None, log_path: Path) -> None:
    if proc is None:
        return
    t0 = time.monotonic()
    if proc.poll() is None:
        if os.name == "nt":
            proc.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            proc.send_signal(signal.SIGINT)
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            result.error += " | graceful shutdown timed out; process killed"
            proc.kill()
            proc.wait(timeout=10)
    result.shutdown_seconds = round(time.monotonic() - t0, 2)
    result.exit_code = proc.returncode
    lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    result.log_tail = [redact(line) for line in lines[-25:]]


def probe(result: ServiceResult, name: str, method: str, url: str, expect: set[int], expectation: str,
          **kw: object) -> None:
    status, body = http(method, url, **kw)  # type: ignore[arg-type]
    result.probes.append(Probe(name, method, url, status, status in expect, expectation,
                               redact(body[:300].replace("\n", " "))))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--backend-python", default=sys.executable)
    parser.add_argument("--twin-python", default=sys.executable)
    parser.add_argument("--with-frontend", action="store_true")
    parser.add_argument("--backend-port", type=int, default=18000)
    parser.add_argument("--twin-port", type=int, default=18010)
    parser.add_argument("--frontend-port", type=int, default=13000)
    args = parser.parse_args()

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_dir = RESULTS / stamp
    run_dir.mkdir(parents=True, exist_ok=True)
    base_env = {k: v for k, v in os.environ.items()
                if not k.startswith(("SENTINEL_DATABASE", "SENTINEL_REDIS"))}
    results: list[ServiceResult] = []

    # --- backend gateway: development profile, no DB/Redis => bounded memory adapters ---
    b = ServiceResult("backend", [args.backend_python, "-m", "uvicorn", "backend.main:app", "--host", HOST,
                                  "--port", str(args.backend_port), "--no-access-log",
                                  "--timeout-graceful-shutdown", "10"], args.backend_port)
    benv = {**base_env, "SENTINEL_ENVIRONMENT": "development", "PYTHONPATH": str(REPO)}
    burl = f"http://{HOST}:{args.backend_port}"
    proc = start(b, benv, f"{burl}/api/v1/health/ready", run_dir / "backend.log", 60)
    if b.started:
        probe(b, "liveness", "GET", f"{burl}/api/v1/health/live", {200}, "200")
        probe(b, "readiness", "GET", f"{burl}/api/v1/health/ready", {200}, "200")
        probe(b, "openapi", "GET", f"{burl}/openapi.json", {200}, "200")
        probe(b, "unauthenticated risk submit is rejected", "POST", f"{burl}/v1/risk-assessments",
              {401, 403, 422}, "401/403/422, never 2xx", body=b"{}",
              headers={"Content-Type": "application/json"})
        status, line = ws_upgrade_status(args.backend_port, "/api/v1/events/ws")
        b.probes.append(Probe("websocket upgrade without credentials", "GET(Upgrade)",
                              f"ws://{HOST}:{args.backend_port}/api/v1/events/ws", status,
                              status is not None and status != 101, "rejected (not 101)", line))
    stop(b, proc, run_dir / "backend.log")
    results.append(b)

    # --- backend restart ---
    r = ServiceResult("backend-restart", b.command, args.backend_port)
    proc = start(r, benv, f"{burl}/api/v1/health/ready", run_dir / "backend-restart.log", 60)
    if r.started:
        probe(r, "readiness after restart", "GET", f"{burl}/api/v1/health/ready", {200}, "200")
    stop(r, proc, run_dir / "backend-restart.log")
    results.append(r)

    # --- digital twin (in-memory service per digital_twin/README.md) ---
    t = ServiceResult("digital_twin", [args.twin_python, "-m", "uvicorn", "digital_twin.api.app:app", "--host",
                                       HOST, "--port", str(args.twin_port), "--timeout-graceful-shutdown",
                                       "10"], args.twin_port)
    turl = f"http://{HOST}:{args.twin_port}"
    proc = start(t, {**base_env, "PYTHONPATH": str(REPO)}, f"{turl}/health", run_dir / "digital_twin.log", 60)
    if t.started:
        probe(t, "health", "GET", f"{turl}/health", {200}, "200")
        probe(t, "metrics", "GET", f"{turl}/metrics", {200}, "200")
        probe(t, "simulations list without credentials", "GET", f"{turl}/v1/simulations", {200, 401, 403},
              "recorded as observed (tenant enforcement is a Phase 8 open item)")
    stop(t, proc, run_dir / "digital_twin.log")
    results.append(t)

    # --- frontend dev server (mock flags explicitly off) ---
    if args.with_frontend:
        npm = "npm.cmd" if os.name == "nt" else "npm"
        f = ServiceResult("frontend", [npm, "run", "dev", "--", "--hostname", HOST, "--port",
                                       str(args.frontend_port)], args.frontend_port)
        fenv = {**base_env, "NEXT_PUBLIC_ENABLE_MOCK_AUTH": "false", "NEXT_PUBLIC_ENABLE_API_MOCKS": "false",
                "NEXT_TELEMETRY_DISABLED": "1"}
        furl = f"http://{HOST}:{args.frontend_port}"
        proc = start(f, fenv, f"{furl}/login", run_dir / "frontend.log", 180, cwd=REPO / "frontend")
        if f.started:
            probe(f, "login page", "GET", f"{furl}/login", {200}, "200")
        stop(f, proc, run_dir / "frontend.log")
        if os.name == "nt" and proc is not None:  # npm spawns node children; clean up only our tree
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, check=False)
        results.append(f)

    not_run = {name: "NOT_RUN — not started in the lightweight profile (no Docker on host)" for name in (
        "postgresql", "alembic migrations", "redis", "qdrant", "security service (no HTTP service; library only)",
        "ml inference service", "knowledge_security service", "nginx reverse proxy", "prometheus", "grafana",
        "alertmanager", "mlflow")}
    report = {
        "generated_at": datetime.now(UTC).isoformat(),
        "profile": "lightweight (NOT the complete integrated platform)",
        "host": {"python": sys.version.split()[0], "platform": sys.platform, "cpu_count": os.cpu_count()},
        "services": [asdict(s) for s in results],
        "not_run": not_run,
    }
    (run_dir / "summary.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    failed = [s.name for s in results if not s.started or not all(p.ok for p in s.probes)]
    print(json.dumps({"run_dir": str(run_dir), "failed": failed,
                      "startup_seconds": {s.name: s.startup_seconds for s in results}}, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
