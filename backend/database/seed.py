"""Provision one deterministic synthetic development fixture."""
import asyncio
from uuid import UUID, NAMESPACE_URL, uuid5

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert

from backend.config import Settings
from backend.database.connection import Database
from backend.database import models as m


def fixture_id(name: str) -> UUID:
    return uuid5(NAMESPACE_URL, "urn:sentinel:synthetic:v1:" + name)


async def seed(db: Database) -> None:
    org = fixture_id("organization")
    async with db.sessions.begin() as session:
        await session.execute(text("SELECT set_config('sentinel.organization_id', :org, true)"),
                              {"org": str(org)})
        await session.execute(insert(m.Organization).values(id=org, organization_ref=org)
                              .on_conflict_do_nothing(index_elements=["id"]))
        rows = [
            (m.User, dict(subject_ref=fixture_id("subject"))),
            (m.AgentReference, dict(agent_ref=fixture_id("agent"))),
            (m.AgentSession, dict(agent_id=fixture_id("agent_refs"), user_id=fixture_id("users"),
                                  session_ref=fixture_id("session"))),
            (m.PolicyReference, dict(policy_ref=fixture_id("policy"), version="fixture-v1")),
            (m.ModelMetadata, dict(model_ref=fixture_id("model"), version="fixture-v1")),
            (m.SecurityEvent, dict(session_id=fixture_id("agent_sessions"), policy_id=fixture_id("policy_refs"),
                                   request_id=fixture_id("request"), kind="synthetic.observation")),
            (m.RiskAssessment, dict(event_id=fixture_id("security_events"), model_id=fixture_id("model_metadata"), score=0.1)),
            (m.ApprovalRequestReference, dict(event_id=fixture_id("security_events"), approval_ref=fixture_id("approval"))),
            (m.AuditEventReference, dict(event_id=fixture_id("security_events"), audit_ref=fixture_id("audit"))),
            (m.ServiceHealth, dict(service="synthetic-gateway", status="healthy")),
            (m.ResearchExperiment, dict(experiment_ref=fixture_id("experiment"), dataset_ref=fixture_id("synthetic-dataset"))),
            (m.BenchmarkResult, dict(experiment_id=fixture_id("research_experiments"), metric="latency", unit="ms", value=7.0)),
        ]
        for model, fields in rows:
            await session.execute(insert(model).values(id=fixture_id(model.__tablename__),
                                  organization_id=org, **fields).on_conflict_do_nothing(index_elements=["id"]))


async def main() -> None:
    config = Settings.from_env()
    if config.environment != "development" or not config.database_url:
        raise SystemExit("Seed requires a development database URL")
    db = Database(config.database_url.get_secret_value(), config.pool_size)
    try:
        await seed(db)
    finally:
        await db.engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
