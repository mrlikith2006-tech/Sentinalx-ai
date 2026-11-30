"""Agent trust scoring framework (Phase 2, step S6 — expanded S1 component).

Trust score is *contextual security metadata*: bounded, explainable evidence
that policy and risk components may consume. It is NEVER authorization —
a high trust score cannot grant access to any protected resource, and a low
score cannot by itself deny one (denial is the policy engine's job).

Scope boundary: this module implements deterministic baseline scoring only.
Behavioral ML, graph networks and adaptive learning are DeepSeek V4 Flash's
responsibility; ``BehavioralSignals`` is a typed placeholder interface for
future producers and contributes nothing today.

IMPORTANT: the default weights in ``TrustConfig`` are EXPERIMENTAL heuristics,
not empirically validated. They require calibration against real incident
data before production reliance (see security/identity/README.md).
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import Literal, Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from security.identity.agent_registry import AgentState
from security.identity.authentication import PrincipalKind


class TrustClass(str, Enum):
    """Proposed trust classifications (ordered best -> worst)."""
    VERIFIED = "verified"
    LIMITED = "limited"
    RESTRICTED = "restricted"
    SUSPENDED = "suspended"
    UNKNOWN = "unknown"


class TrustStatus(str, Enum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    STALE = "stale"


class TrustConfig(BaseModel):
    """Versioned scoring configuration. ``config_version`` is stamped on every
    assessment so historical scores remain interpretable."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    config_version: str = "trust-config-0.1.0-exp"
    base_score: float = Field(default=0.5, ge=0, le=1)
    max_assessment_age_seconds: float = Field(default=3600, gt=0)
    # Factor weights (sum need not equal 1; contributions are bounded deltas).
    weight_identity: float = 0.20
    weight_session: float = 0.15
    weight_policy_compliance: float = 0.15
    weight_activity: float = 0.10
    weight_incidents: float = 0.15
    weight_freshness: float = 0.05
    weight_availability: float = 0.10
    weight_lifecycle: float = 0.10
    # Classification thresholds on the final [0,1] score.
    verified_threshold: float = Field(default=0.80, ge=0, le=1)
    limited_threshold: float = Field(default=0.60, ge=0, le=1)
    restricted_threshold: float = Field(default=0.35, ge=0, le=1)
    # Human adjustment bounds (absolute delta applied to raw score).
    max_adjustment: float = Field(default=0.30, ge=0, le=0.5)
    adjustment_ttl_seconds: float = Field(default=86400, gt=0)


class BehavioralSignals(BaseModel):
    """TYPED PLACEHOLDER for future behavioral/ML signals (DeepSeek scope).

    Producers may populate these fields later; the baseline scorer ignores
    them entirely. Present only so call sites have a stable contract.
    """
    model_config = ConfigDict(frozen=True, extra="forbid")
    anomaly_score: float | None = Field(default=None, ge=0, le=1)
    drift_detected: bool | None = None
    producer: str | None = None


class TrustSignals(BaseModel):
    """Observed inputs. ``None`` means the signal was unavailable — handled
    as a missing signal (factor recorded, zero contribution, listed)."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    agent_state: AgentState
    principal_kind: PrincipalKind
    # Verified identity
    identity_verified: bool = False
    authn_method: str = "oidc.jwt"
    credential_age_seconds: float = Field(default=0, ge=0)
    mfa_evidence: bool = False
    # Session
    session_valid: bool | None = None
    session_age_seconds: float | None = Field(default=None, ge=0)
    # History-derived (supplied by caller from policy/audit stores)
    policy_compliance_rate: float | None = Field(default=None, ge=0, le=1)
    authorized_activity_count_30d: int | None = Field(default=None, ge=0)
    recent_auth_failures: int = Field(default=0, ge=0)
    # Human-reviewed incidents (opaque references only — no payloads)
    open_incident_refs: tuple[str, ...] = ()
    # Freshness / availability
    signal_age_seconds: float | None = Field(default=None, ge=0)
    service_available: bool | None = None
    # Lifecycle extras
    credential_rotated_recently: bool = False
    # Future behavioral signals — ignored by baseline scorer.
    behavioral: BehavioralSignals | None = None


class TrustFactor(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    name: str
    weight: float
    contribution: float
    missing: bool = False
    detail: str = ""


class TrustAdjustment(BaseModel):
    """Human-controlled trust adjustment. Bounded, reasoned, expiring."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    adjustment_id: UUID
    organization_id: UUID
    subject_ref: UUID
    delta: float
    reason: str = Field(min_length=1, max_length=512)
    actor_ref: UUID
    actor_kind: Literal["human"] = "human"
    created_at: datetime
    expires_at: datetime


class TrustAssessment(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    assessment_id: UUID
    organization_id: UUID
    subject_ref: UUID
    score: float = Field(ge=0, le=1)
    classification: TrustClass
    status: TrustStatus
    factors: tuple[TrustFactor, ...]
    missing_signals: tuple[str, ...]
    adjustments_applied: tuple[UUID, ...]
    config_version: str
    computed_at: datetime
    fresh_until: datetime

    def is_fresh(self, now: datetime | None = None) -> bool:
        return (now or datetime.now(UTC)) < self.fresh_until


class TrustEventKind(str, Enum):
    ASSESSED = "trust.assessed"
    CLASS_CHANGED = "trust.class_changed"
    ADJUSTED = "trust.adjusted"
    CONFIG_UPDATED = "trust.config_updated"


class TrustEvent(BaseModel):
    model_config = ConfigDict(frozen=True)
    event_id: UUID = Field(default_factory=uuid4)
    organization_id: UUID
    subject_ref: UUID
    kind: TrustEventKind
    actor_kind: str
    actor_ref: UUID
    occurred_at: datetime
    detail: str = Field(default="", max_length=256)


class TrustEventSink(Protocol):
    async def publish(self, event: TrustEvent) -> None: ...


class NullTrustEventSink:
    async def publish(self, event: TrustEvent) -> None:
        return None


class TrustStore(Protocol):
    """Persistence port: assessments history + adjustments + events."""
    async def record_assessment(self, a: TrustAssessment) -> None: ...
    async def latest_assessment(self, org: UUID, subject: UUID
                                ) -> TrustAssessment | None: ...
    async def assessments_for(self, org: UUID, subject: UUID,
                              limit: int = 50) -> list[TrustAssessment]: ...
    async def put_adjustment(self, adj: TrustAdjustment) -> None: ...
    async def active_adjustments(self, org: UUID, subject: UUID,
                                 now: datetime) -> list[TrustAdjustment]: ...
    async def append_event(self, event: TrustEvent) -> None: ...
    async def events_for(self, org: UUID, subject: UUID | None
                         ) -> list[TrustEvent]: ...


class InMemoryTrustStore:
    def __init__(self) -> None:
        self._assessments: dict[tuple[UUID, UUID], list[TrustAssessment]] = {}
        self._adjustments: list[TrustAdjustment] = []
        self._events: list[TrustEvent] = []

    async def record_assessment(self, a: TrustAssessment) -> None:
        self._assessments.setdefault((a.organization_id, a.subject_ref), []).append(a)

    async def latest_assessment(self, org: UUID, subject: UUID
                                ) -> TrustAssessment | None:
        rows = self._assessments.get((org, subject), [])
        return rows[-1] if rows else None

    async def assessments_for(self, org: UUID, subject: UUID,
                              limit: int = 50) -> list[TrustAssessment]:
        rows = self._assessments.get((org, subject), [])
        return list(reversed(rows))[:limit]

    async def put_adjustment(self, adj: TrustAdjustment) -> None:
        self._adjustments.append(adj)

    async def active_adjustments(self, org: UUID, subject: UUID,
                                 now: datetime) -> list[TrustAdjustment]:
        return [a for a in self._adjustments
                if a.organization_id == org and a.subject_ref == subject
                and a.expires_at > now]

    async def append_event(self, event: TrustEvent) -> None:
        self._events.append(event)

    async def events_for(self, org: UUID, subject: UUID | None
                         ) -> list[TrustEvent]:
        return sorted((e for e in self._events if e.organization_id == org
                       and (subject is None or e.subject_ref == subject)),
                      key=lambda e: e.occurred_at)


class TrustScorer:
    """Deterministic, configurable, explainable baseline scorer.

    Every factor records its weight, signed contribution and whether the
    underlying signal was missing. Missing signals contribute 0 and are
    surfaced in ``missing_signals`` — they never silently pass as positive.
    """

    def __init__(self, config: TrustConfig | None = None,
                 store: TrustStore | None = None,
                 sink: TrustEventSink | None = None) -> None:
        self._config = config or TrustConfig()
        self._store = store if store is not None else InMemoryTrustStore()
        self._sink = sink if sink is not None else NullTrustEventSink()

    @property
    def config(self) -> TrustConfig:
        return self._config

    @property
    def store(self) -> TrustStore:
        return self._store

    def _classify(self, score: float, signals: TrustSignals) -> TrustClass:
        # Hard overrides first: unverifiable or suspended subjects can never
        # look "verified" regardless of numeric score.
        if not signals.identity_verified:
            return TrustClass.UNKNOWN
        if signals.agent_state in (AgentState.SUSPENDED, AgentState.REVOKED):
            return TrustClass.SUSPENDED
        if signals.agent_state in (AgentState.EXPIRED, AgentState.REGISTERED):
            return TrustClass.RESTRICTED
        c = self._config
        if score >= c.verified_threshold:
            return TrustClass.VERIFIED
        if score >= c.limited_threshold:
            return TrustClass.LIMITED
        if score >= c.restricted_threshold:
            return TrustClass.RESTRICTED
        return TrustClass.SUSPENDED

    async def score(self, organization_id: UUID, subject_ref: UUID,
                    signals: TrustSignals) -> TrustAssessment:
        now = datetime.now(UTC)
        c = self._config
        factors: list[TrustFactor] = []
        missing: list[str] = []
        raw = c.base_score

        def add(name: str, weight: float, delta: float,
                detail: str = "", is_missing: bool = False) -> None:
            nonlocal raw
            if is_missing:
                missing.append(name)
            else:
                raw += delta
            factors.append(TrustFactor(name=name, weight=weight,
                                       contribution=0.0 if is_missing else delta,
                                       missing=is_missing, detail=detail))

        # -- verified identity status -------------------------------------
        if signals.identity_verified:
            add("identity_verified", c.weight_identity, 0.15, "verified")
        else:
            add("identity_verified", c.weight_identity, -0.30,
                "unverified", is_missing=not signals.identity_verified)
        if signals.mfa_evidence:
            add("mfa_evidence", 0.05, 0.05, "mfa")
        age_days = signals.credential_age_seconds / (90 * 24 * 3600)
        staleness = max(0.0, min(1.0, age_days)) * 0.10
        if staleness:
            add("credential_age", 0.05, -staleness, f"age_days={age_days:.1f}")

        # -- session validity ----------------------------------------------
        if signals.session_valid is None:
            add("session_validity", c.weight_session, 0.0,
                "signal_unavailable", is_missing=True)
        elif signals.session_valid:
            add("session_validity", c.weight_session, 0.10, "valid")
        else:
            add("session_validity", c.weight_session, -0.20, "invalid")

        # -- policy compliance history --------------------------------------
        if signals.policy_compliance_rate is None:
            add("policy_compliance", c.weight_policy_compliance, 0.0,
                "no_history", is_missing=True)
        else:
            delta = (signals.policy_compliance_rate - 0.5) * 0.20
            add("policy_compliance", c.weight_policy_compliance, delta,
                f"rate={signals.policy_compliance_rate:.2f}")

        # -- authorized activity history ------------------------------------
        if signals.authorized_activity_count_30d is None:
            add("authorized_activity", c.weight_activity, 0.0,
                "no_history", is_missing=True)
        else:
            activity = min(signals.authorized_activity_count_30d, 1000)
            add("authorized_activity", c.weight_activity,
                min(0.10, activity / 1000 * 0.10), f"count_30d={activity}")

        # -- human-reviewed incidents ---------------------------------------
        if signals.open_incident_refs:
            add("incidents", c.weight_incidents,
                -min(0.40, 0.15 * len(signals.open_incident_refs)),
                f"open={len(signals.open_incident_refs)}")
        else:
            add("incidents", c.weight_incidents, 0.05, "none_open")

        # -- freshness --------------------------------------------------------
        if signals.signal_age_seconds is None:
            add("signal_freshness", c.weight_freshness, 0.0,
                "unknown_age", is_missing=True)
        elif signals.signal_age_seconds <= c.max_assessment_age_seconds:
            add("signal_freshness", c.weight_freshness, 0.05, "fresh")
        else:
            add("signal_freshness", c.weight_freshness, -0.10, "stale_signals")

        # -- service availability ---------------------------------------------
        if signals.service_available is None:
            add("service_availability", c.weight_availability, 0.0,
                "unknown", is_missing=True)
        elif signals.service_available:
            add("service_availability", c.weight_availability, 0.05, "up")
        else:
            add("service_availability", c.weight_availability, -0.15, "down")

        # -- lifecycle ----------------------------------------------------------
        if signals.agent_state is AgentState.ACTIVE:
            add("agent_state", c.weight_lifecycle, 0.10, "active")
        elif signals.agent_state is AgentState.REGISTERED:
            add("agent_state", c.weight_lifecycle, 0.0, "registered")
        elif signals.agent_state is AgentState.SUSPENDED:
            add("agent_state", c.weight_lifecycle, -0.30, "suspended")
        else:
            add("agent_state", c.weight_lifecycle, -0.50, signals.agent_state.value)

        if signals.recent_auth_failures:
            failures = min(signals.recent_auth_failures, 10)
            add("recent_failures", 0.10, -min(0.30, failures * 0.03),
                f"count={failures}")
        if signals.credential_rotated_recently:
            add("recent_rotation", 0.05, -0.05, "rotation_in_progress")

        # -- human adjustments (bounded, expiring) -------------------------------
        applied: list[UUID] = []
        adjustments = await self._store.active_adjustments(
            organization_id, subject_ref, now)
        adj_delta = 0.0
        for adj in adjustments:
            adj_delta += max(-c.max_adjustment, min(c.max_adjustment, adj.delta))
            applied.append(adj.adjustment_id)
        if adj_delta:
            raw += adj_delta
            factors.append(TrustFactor(
                name="human_adjustment", weight=0.0, contribution=adj_delta,
                detail=f"{len(applied)} adjustment(s)"))

        score = round(max(0.0, min(1.0, raw)), 4)
        classification = self._classify(score, signals)
        status = (TrustStatus.UNAVAILABLE
                  if classification is TrustClass.UNKNOWN else TrustStatus.AVAILABLE)

        assessment = TrustAssessment(
            assessment_id=uuid4(), organization_id=organization_id,
            subject_ref=subject_ref, score=score, classification=classification,
            status=status, factors=tuple(factors),
            missing_signals=tuple(missing), adjustments_applied=tuple(applied),
            config_version=c.config_version, computed_at=now,
            fresh_until=now + timedelta(seconds=c.max_assessment_age_seconds))
        await self._store.record_assessment(assessment)
        await self._emit(organization_id, subject_ref,
                         TrustEventKind.ASSESSED, "system", UUID(int=0),
                         f"score={score} class={classification.value}")
        return assessment

    async def adjust(self, actor_ref: UUID, organization_id: UUID,
                     subject_ref: UUID, delta: float, *, reason: str,
                     actor_kind: Literal["human"] = "human"
                     ) -> TrustAdjustment:
        """Human-controlled trust adjustment. Bounded by config; requires a
        human actor (enforced by caller scope in composition — the signature
        makes agent adjustment impossible to express)."""
        if actor_kind != "human":
            raise ValueError("trust adjustments require a human actor")
        c = self._config
        bounded = max(-c.max_adjustment, min(c.max_adjustment, delta))
        now = datetime.now(UTC)
        adjustment = TrustAdjustment(
            adjustment_id=uuid4(), organization_id=organization_id,
            subject_ref=subject_ref, delta=bounded, reason=reason[:512],
            actor_ref=actor_ref, actor_kind="human", created_at=now,
            expires_at=now + timedelta(seconds=c.adjustment_ttl_seconds))
        await self._store.put_adjustment(adjustment)
        await self._emit(organization_id, subject_ref,
                         TrustEventKind.ADJUSTED, actor_kind, actor_ref,
                         f"delta={bounded:+.2f} {reason[:100]}")
        return adjustment

    async def history(self, organization_id: UUID, subject_ref: UUID,
                      limit: int = 50) -> list[TrustAssessment]:
        return await self._store.assessments_for(organization_id, subject_ref, limit)

    async def latest(self, organization_id: UUID, subject_ref: UUID
                     ) -> TrustAssessment | None:
        return await self._store.latest_assessment(organization_id, subject_ref)

    async def events(self, organization_id: UUID,
                     subject_ref: UUID | None = None) -> list[TrustEvent]:
        return await self._store.events_for(organization_id, subject_ref)

    async def _emit(self, org: UUID, subject: UUID, kind: TrustEventKind,
                    actor_kind: str, actor_ref: UUID, detail: str) -> None:
        await self._store.append_event(TrustEvent(
            organization_id=org, subject_ref=subject, kind=kind,
            actor_kind=actor_kind, actor_ref=actor_ref,
            occurred_at=datetime.now(UTC), detail=detail[:256]))
        await self._sink.publish(TrustEvent(
            organization_id=org, subject_ref=subject, kind=kind,
            actor_kind=actor_kind, actor_ref=actor_ref,
            occurred_at=datetime.now(UTC), detail=detail[:256]))
