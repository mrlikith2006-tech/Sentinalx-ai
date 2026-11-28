"""Runs exclusively against a fresh temporary PostgreSQL cluster."""
import asyncio
import base64
import hashlib
import hmac
import secrets
import shutil
import socket
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from backend.contracts.gateway import Context
from backend.contracts.runtime_agents import WorkflowContext
from backend.contracts.security_events import Event, Kind
from backend.core.orchestrator import Orchestrator
from backend.core.risk_engine import RiskEngine, Signals
from backend.core.workflow_store import PostgresWorkflowStore
from backend.database.cache import read_health
from backend.database.connection import Database
from backend.database.event_delivery import PostgresDeliveryStore
from backend.database.models import AgentSession, OutboxEvent, ServiceHealth, User
from backend.database.risk_history import PostgresRiskHistory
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
        from unittest.mock import AsyncMock, Mock

        from fastapi.testclient import TestClient

        from backend.config import Settings
        from backend.contracts.gateway import Identity
        from backend.main import create_app

        access = Mock(authenticate=AsyncMock(return_value=Identity(organization_id=org, agent_ref=uuid4())),
                      authorize=AsyncMock(return_value=True))
        with TestClient(create_app(Settings(environment="testing", database_url=url), api_access=access)) as client:
            for path in ("agents", "sessions", "security/assessments", "approvals", "policies", "audit",
                         "models", "experiments", "benchmarks"):
                response = client.get("/api/v1/" + path, headers={"Authorization": "Bearer synthetic"})
                assert response.status_code == 200 and len(response.json()["data"]["items"]) == 1
            access.authenticate.return_value = Identity(organization_id=uuid4(), agent_ref=uuid4())
            response = client.get("/api/v1/agents", headers={"Authorization": "Bearer synthetic"})
            assert response.json()["data"]["items"] == []
        event = Event(kind=Kind.EXPERIMENT_FINISHED, organization_id=org, subject_ref=uuid4(),
                      correlation_id=uuid4(), producer="research")
        deliveries = PostgresDeliveryStore(db)
        assert await deliveries.reserve(event) == "pending"
        await deliveries.finish(event, "failed")
        assert await PostgresDeliveryStore(db).outstanding(org, 1) == [event]
        assert await deliveries.outstanding(uuid4(), 1) == []
        await deliveries.finish(event, "delivered")
        assert await deliveries.reserve(event) == "delivered"
        from backend.contracts.gateway import SecurityEvent as TerminalRecord
        from backend.database.models import DecisionReceipt
        decision_id = uuid4()
        record = TerminalRecord(identity=Identity(organization_id=org, agent_ref=uuid4()),
                                decision_id=decision_id, request_id=event.correlation_id,
                                stages=("authorization",), result="authorization_denied",
                                occurred_at=event.occurred_at, policy_version="synthetic")
        first = event.model_copy(update={"event_id": uuid4(), "subject_ref": decision_id})
        conflicting = event.model_copy(update={"subject_ref": decision_id})
        with pytest.raises(ValueError, match="Event ID conflict"):
            await deliveries.reserve_decision(record, [first, conflicting])
        assert await deliveries.get(org, first.event_id) is None
        async with db.transaction(org) as repo:
            assert await repo.get(DecisionReceipt, decision_id) is None
        await deliveries.reserve_decision(record, [first])
        await deliveries.reserve_decision(record, [first])
        async with db.transaction(org) as repo:
            saved = await repo.get(DecisionReceipt, decision_id)
            assert saved and saved.summary["outcome"] == "authorization_denied"
        risk = RiskEngine(PostgresRiskHistory(db))
        report = await risk.assess(Context(organization_id=org, agent_ref=uuid4(), request_id=uuid4(),
                                   decision_id=uuid4()), Signals())
        assert await PostgresRiskHistory(db).get(org, report.assessment_id) == report
        assert await risk.history.get(uuid4(), report.assessment_id) is None
        engine = Orchestrator(PostgresWorkflowStore(db))
        await engine.start()
        try:
            run = await engine.submit(WorkflowContext(organization_id=org, request_id=uuid4(),
                                      agent_ref=uuid4(), evidence_ref=uuid4()))
            assert await run.completion == "blocked"
        finally:
            await engine.close()
        reader = PostgresWorkflowStore(db)
        trace = await reader.history(org, run.workflow_id)
        assert trace[0].state == "running" and trace[-1].state == "blocked"
        assert not await reader.history(uuid4(), run.workflow_id)
        async with db.engine.begin() as conn:
            await conn.execute(text("CREATE ROLE fixture_reader"))
            await conn.execute(text("GRANT SELECT, INSERT ON ALL TABLES IN SCHEMA public TO fixture_reader"))
        async with db.sessions.begin() as session:
            await session.execute(text("SET LOCAL ROLE fixture_reader"))
            assert await session.scalar(select(func.count()).select_from(User)) == 0
            await session.execute(text("SELECT set_config('sentinel.organization_id', :id, true)"), {"id": str(org)})
            assert await session.scalar(select(func.count()).select_from(User)) == 1
        async with db.transaction(org) as repo:
            assert (await repo.recent(User))[0].created_at.utcoffset() == timedelta(0)
        with pytest.raises(RuntimeError):
            async with db.transaction(org) as repo:
                await repo.insert(ServiceHealth(service="rollback", status="healthy"))
                raise RuntimeError("rollback")
        async with db.transaction(org) as repo:
            assert len(await repo.recent(ServiceHealth)) == 1
            assert len(await repo.recent(OutboxEvent)) == 1
            expired = await repo.insert(ServiceHealth(service="old", status="healthy",
                                        created_at=datetime.now(UTC) - timedelta(days=91)))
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
