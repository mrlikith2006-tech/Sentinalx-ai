"""Gateway-owned metadata. Composite keys keep every relationship within its organization."""
from datetime import datetime
from typing import Any, ClassVar
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    type_annotation_map: ClassVar[dict[Any, Any]] = {str: String(96), datetime: DateTime(timezone=True)}


class Record:
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Organization(Record, Base):
    __tablename__ = "organizations"
    organization_ref: Mapped[UUID] = mapped_column(unique=True)


class ScopedRecord(Record, Base):
    __abstract__ = True
    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"))


class AggregateRiskRecord(ScopedRecord):
    __tablename__ = "aggregate_risk_records"
    report: Mapped[dict] = mapped_column(JSONB)
    __table_args__ = (Index("ix_aggregate_risk_timeline", "organization_id", "created_at", "id"),)


class User(ScopedRecord):
    __tablename__ = "users"
    subject_ref: Mapped[UUID]
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        Index("ix_users_timeline", "organization_id", "created_at", "id"),
        UniqueConstraint("organization_id", "subject_ref"),
    )


class AgentReference(ScopedRecord):
    __tablename__ = "agent_refs"
    agent_ref: Mapped[UUID]
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        Index("ix_agent_refs_timeline", "organization_id", "created_at", "id"),
        UniqueConstraint("organization_id", "agent_ref"),
    )


class AgentSession(ScopedRecord):
    __tablename__ = "agent_sessions"
    agent_id: Mapped[UUID]
    user_id: Mapped[UUID]
    session_ref: Mapped[UUID]
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        Index("ix_agent_sessions_timeline", "organization_id", "created_at", "id"),
        ForeignKeyConstraint(["organization_id", "agent_id"],
                             ["agent_refs.organization_id", "agent_refs.id"]),
        Index("ix_agent_sessions_agent_id", "organization_id", "agent_id"),
        ForeignKeyConstraint(["organization_id", "user_id"],
                             ["users.organization_id", "users.id"]),
        Index("ix_agent_sessions_user_id", "organization_id", "user_id"),
        UniqueConstraint("organization_id", "session_ref"),
    )


class PolicyReference(ScopedRecord):
    __tablename__ = "policy_refs"
    policy_ref: Mapped[UUID]
    version: Mapped[str]
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        Index("ix_policy_refs_timeline", "organization_id", "created_at", "id"),
        UniqueConstraint("organization_id", "policy_ref", "version"),
    )


class ModelMetadata(ScopedRecord):
    __tablename__ = "model_metadata"
    model_ref: Mapped[UUID]
    version: Mapped[str]
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        Index("ix_model_metadata_timeline", "organization_id", "created_at", "id"),
        UniqueConstraint("organization_id", "model_ref", "version"),
    )


class SecurityEvent(ScopedRecord):
    __tablename__ = "security_events"
    session_id: Mapped[UUID]
    policy_id: Mapped[UUID]
    request_id: Mapped[UUID]
    kind: Mapped[str]
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        Index("ix_security_events_timeline", "organization_id", "created_at", "id"),
        ForeignKeyConstraint(["organization_id", "session_id"],
                             ["agent_sessions.organization_id", "agent_sessions.id"]),
        Index("ix_security_events_session_id", "organization_id", "session_id"),
        ForeignKeyConstraint(["organization_id", "policy_id"],
                             ["policy_refs.organization_id", "policy_refs.id"]),
        Index("ix_security_events_policy_id", "organization_id", "policy_id"),
        UniqueConstraint("organization_id", "request_id", "kind"),
    )


class RiskAssessment(ScopedRecord):
    __tablename__ = "risk_assessments"
    event_id: Mapped[UUID]
    model_id: Mapped[UUID]
    score: Mapped[float]
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        Index("ix_risk_assessments_timeline", "organization_id", "created_at", "id"),
        ForeignKeyConstraint(["organization_id", "event_id"],
                             ["security_events.organization_id", "security_events.id"]),
        Index("ix_risk_assessments_event_id", "organization_id", "event_id"),
        ForeignKeyConstraint(["organization_id", "model_id"],
                             ["model_metadata.organization_id", "model_metadata.id"]),
        Index("ix_risk_assessments_model_id", "organization_id", "model_id"),
        CheckConstraint("score >= 0 AND score <= 1"),
    )


class ApprovalRequestReference(ScopedRecord):
    __tablename__ = "approval_refs"
    event_id: Mapped[UUID]
    approval_ref: Mapped[UUID]
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        Index("ix_approval_refs_timeline", "organization_id", "created_at", "id"),
        ForeignKeyConstraint(["organization_id", "event_id"],
                             ["security_events.organization_id", "security_events.id"]),
        Index("ix_approval_refs_event_id", "organization_id", "event_id"),
        UniqueConstraint("organization_id", "approval_ref"),
    )


class AuditEventReference(ScopedRecord):
    __tablename__ = "audit_refs"
    event_id: Mapped[UUID]
    audit_ref: Mapped[UUID]
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        Index("ix_audit_refs_timeline", "organization_id", "created_at", "id"),
        ForeignKeyConstraint(["organization_id", "event_id"],
                             ["security_events.organization_id", "security_events.id"]),
        Index("ix_audit_refs_event_id", "organization_id", "event_id"),
        UniqueConstraint("organization_id", "audit_ref"),
    )


class ServiceHealth(ScopedRecord):
    __tablename__ = "service_health"
    service: Mapped[str]
    status: Mapped[str]
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        Index("ix_service_health_timeline", "organization_id", "created_at", "id"),
        CheckConstraint("status IN ('healthy','degraded','unavailable')"),
    )


class ResearchExperiment(ScopedRecord):
    __tablename__ = "research_experiments"
    experiment_ref: Mapped[UUID]
    dataset_ref: Mapped[UUID]
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        Index("ix_research_experiments_timeline", "organization_id", "created_at", "id"),
        UniqueConstraint("organization_id", "experiment_ref"),
    )


class BenchmarkResult(ScopedRecord):
    __tablename__ = "benchmark_results"
    experiment_id: Mapped[UUID]
    metric: Mapped[str]
    unit: Mapped[str]
    value: Mapped[float]
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        Index("ix_benchmark_results_timeline", "organization_id", "created_at", "id"),
        ForeignKeyConstraint(["organization_id", "experiment_id"],
                             ["research_experiments.organization_id", "research_experiments.id"]),
        Index("ix_benchmark_results_experiment_id", "organization_id", "experiment_id"),
        CheckConstraint("value > '-Infinity'::float8 AND value < 'Infinity'::float8"),
    )

class OutboxEvent(ScopedRecord):
    __tablename__ = "event_outbox"
    event_id: Mapped[UUID]
    published_at: Mapped[datetime | None]
    __table_args__ = (
        UniqueConstraint("organization_id", "event_id"),
        ForeignKeyConstraint(["organization_id", "event_id"],
                             ["security_events.organization_id", "security_events.id"]),
        Index("ix_outbox_pending", "organization_id", "created_at",
              postgresql_where=text("published_at IS NULL")),
    )



class WorkflowStep(ScopedRecord):
    __tablename__ = "workflow_steps"
    workflow_id: Mapped[UUID]
    request_id: Mapped[UUID]
    agent_ref: Mapped[UUID]
    evidence_ref: Mapped[UUID]
    sequence: Mapped[int]
    state: Mapped[str]
    role: Mapped[str | None]
    attempt: Mapped[int]
    signal: Mapped[str | None]
    __table_args__ = (
        UniqueConstraint("organization_id", "workflow_id", "sequence"),
        CheckConstraint("sequence > 0 AND attempt >= 0"),
    )


class DeliveryRecord(Base):
    __tablename__ = "event_deliveries"
    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"), primary_key=True)
    event_id: Mapped[UUID] = mapped_column(primary_key=True)
    envelope: Mapped[dict] = mapped_column(JSONB)
    state: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    __table_args__ = (
        CheckConstraint("state IN ('pending', 'failed', 'delivered')"),
        Index("ix_event_delivery_recovery", "organization_id", "created_at", "event_id",
              postgresql_where=text("state <> 'delivered'")),
    )


class DecisionReceipt(ScopedRecord):
    __tablename__ = "decision_receipts"
    summary: Mapped[dict] = mapped_column(JSONB)
