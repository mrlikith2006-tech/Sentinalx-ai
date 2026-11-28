"""Runs exclusively against a fresh temporary PostgreSQL cluster."""
import asyncio
import os
from pathlib import Path
import secrets
import base64
import hashlib
import hmac
import shutil
import socket
import subprocess
import sys
from uuid import uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from backend.database.connection import Database
from backend.database.models import AgentSession, OutboxEvent, ServiceHealth, User
from backend.database.cache import read_health
from datetime import datetime, timedelta, timezone
from backend.database.seed import fixture_id, seed


def test_database(tmp_path, monkeypatch):
    initdb = shutil.which("initdb")
    if not initdb:
        pytest.skip("PostgreSQL initdb and pg_ctl must be on PATH")
    data = tmp_path / "pgdata"
    password = secrets.token_hex(24)
    salt = secrets.token_bytes(16)
    salted = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 4096)
    stored = hashlib.sha256(hmac.digest(salted, b"Client Key", "sha256")).digest()
    server = hmac.digest(salted, b"Server Key", "sha256")
    def encode(value: bytes) -> str:
        return base64.b64encode(value).decode("ascii")
    verifier = tmp_path / "bootstrap.verifier"
    verifier.write_text(f"SCRAM-SHA-256$4096:{encode(salt)}${encode(stored)}:{encode(server)}\n")
    try:
        subprocess.run([initdb, "-D", str(data), "-U", "fixture_admin", "-A", "scram-sha-256",
                        f"--pwfile={verifier}", "--encoding=UTF8", "--no-locale"], check=True)
    finally:
        verifier.unlink()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    ctl = ["pg_ctl", "-D", str(data), "-w"]
    subprocess.run(ctl + ["-l", str(tmp_path / "pg.log"), "-o", f"-h 127.0.0.1 -p {port}", "start"], check=True)
    try:
        url = f"postgresql+asyncpg://fixture_admin:{password}@127.0.0.1:{port}/postgres"
        monkeypatch.setenv("SENTINEL_DATABASE_URL", url)
        migrate = [sys.executable, "-m", "alembic", "-c", "backend/alembic.ini"]
        for action in (["upgrade", "head"], ["downgrade", "base"], ["upgrade", "head"], ["check"]):
            subprocess.run(migrate + action, check=True)
        asyncio.run(exercise(url))
    finally:
        subprocess.run(ctl + ["-m", "fast", "stop"], check=True)


async def exercise(url):
    db = Database(url, 1)
    org = fixture_id("organization")
    try:
        assert await db.healthy()
        await seed(db)
        await seed(db)
        async with db.engine.begin() as conn:
            await conn.execute(text("CREATE ROLE fixture_reader"))
            await conn.execute(text("GRANT SELECT, INSERT ON ALL TABLES IN SCHEMA public TO fixture_reader"))
        async with db.sessions.begin() as session:
            await session.execute(text("SET LOCAL ROLE fixture_reader"))
            assert await session.scalar(select(func.count()).select_from(User)) == 0
            await session.execute(text("SELECT set_config('sentinel.organization_id', :id, true)"), {"id": str(org)})
            assert await session.scalar(select(func.count()).select_from(User)) == 1
        async with db.transaction(org) as repo:
            assert (await repo.recent(User))[0].created_at.utcoffset().total_seconds() == 0
        with pytest.raises(RuntimeError):
            async with db.transaction(org) as repo:
                await repo.insert(ServiceHealth(service="rollback", status="healthy"))
                raise RuntimeError("rollback")
        async with db.transaction(org) as repo:
            assert len(await repo.recent(ServiceHealth)) == 1
            assert len(await repo.recent(OutboxEvent)) == 1
            expired = await repo.insert(ServiceHealth(service="old", status="healthy",
                                        created_at=datetime.now(timezone.utc) - timedelta(days=91)))
            await repo.expire_metrics(90)
            assert await repo.get(ServiceHealth, expired.id) is None
            assert await read_health(repo, fixture_id("service_health"), None) == "healthy"
        other = uuid4()
        async with db.engine.begin() as conn:
            await conn.execute(text("INSERT INTO organizations (id, organization_ref) VALUES (:id,:id)"), {"id": other})
        with pytest.raises(IntegrityError):
            async with db.transaction(other) as repo:
                await repo.insert(AgentSession(agent_id=fixture_id("agent_refs"), user_id=fixture_id("users"),
                                               session_ref=uuid4()))
    finally:
        await db.engine.dispose()
