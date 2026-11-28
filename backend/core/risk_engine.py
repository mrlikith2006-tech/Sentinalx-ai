"""Deterministic experimental scoring. A risk assessment never grants permissions."""
from collections import deque
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from fractions import Fraction
from typing import Annotated, Literal, Protocol, get_args
from uuid import UUID, uuid4

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from backend.contracts.gateway import Context, Risk
from backend.contracts.interfaces import InferenceRequest


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


Unit = Annotated[float, Field(strict=True, ge=0, le=1)]
Weight = Annotated[int, Field(strict=True, ge=1, le=100)]
Factor = Literal["threat", "behavior", "graph", "privacy", "rag_integrity", "agent_trust"]
Category = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL", "UNKNOWN"]


class Observation(Schema):
    available: bool = Field(strict=True)
    value: float | None = Field(default=None, strict=True, ge=0, le=100)
    scale: Literal["unit", "percent"] = "unit"
    confidence: Unit | None = None
    observed_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def consistent(self):
        present = (self.value is not None, self.confidence is not None, self.observed_at is not None)
        if (self.available and not all(present)) or (not self.available and any(present)):
            raise ValueError("Available observations require value, confidence and observation time")
        if self.scale == "unit" and self.value is not None and self.value > 1:
            raise ValueError("Unit scores cannot exceed one")
        return self


class Signals(Schema):
    threat: Observation | None = None
    behavior: Observation | None = None
    graph: Observation | None = None
    privacy: Observation | None = None
    rag_integrity: Observation | None = None
    agent_trust: Observation | None = None


class Weights(Schema):
    threat: Weight = 25
    behavior: Weight = 15
    graph: Weight = 15
    privacy: Weight = 20
    rag_integrity: Weight = 15
    agent_trust: Weight = 10


class ScoringConfig(Schema):
    version: int = Field(default=1, strict=True, ge=1)
    weights: Weights = Weights()
    min_coverage: Unit = 0.65
    medium: Unit = 0.30
    high: Unit = 0.60
    critical: Unit = 0.85
    max_age_seconds: int = Field(default=300, strict=True, ge=1, le=86400)

    @model_validator(mode="after")
    def ordered(self):
        if not 0 < self.medium < self.high < self.critical or self.min_coverage == 0:
            raise ValueError("Thresholds must increase and minimum coverage must be positive")
        return self


class Attribution(Schema):
    factor: Factor
    status: Literal["used", "missing", "unavailable", "stale", "future", "zero_confidence"]
    normalized_risk: Unit | None = None
    effective_weight: float
    contribution: Unit | None = None


class Explanation(Schema):
    score: Unit | None
    category: Category
    coverage: Unit
    factors: tuple[Attribution, ...]


class Assessment(Schema):
    assessment_id: UUID
    context: Context
    assessed_at: AwareDatetime
    config: ScoringConfig
    review_ref: UUID | None
    signals: Signals
    explanation: Explanation


def exact(value: float) -> Fraction:
    return Fraction(str(value))


def score(signals: Signals, config: ScoringConfig, as_of: datetime) -> Explanation:
    if as_of.utcoffset() is None:
        raise ValueError("Assessment time needs a UTC offset")
    weights = config.weights.model_dump()
    factors = []
    effective = Fraction(0)
    numerator = Fraction(0)
    terms = []
    for name in get_args(Factor):
        weight = weights[name]
        observation = getattr(signals, name)
        mass = term = Fraction(0)
        normalized = None
        if observation is None:
            status = "missing"
        elif not observation.available:
            status = "unavailable"
        elif observation.observed_at.astimezone(UTC) > as_of.astimezone(UTC):
            status = "future"
        elif (as_of.astimezone(UTC) - observation.observed_at.astimezone(UTC)).total_seconds() > config.max_age_seconds:
            status = "stale"
        elif observation.confidence == 0:
            status = "zero_confidence"
        else:
            status = "used"
            risk = exact(observation.value) / (100 if observation.scale == "percent" else 1)
            if name in ("rag_integrity", "agent_trust"):
                risk = 1 - risk
            normalized = float(risk)
            mass = weight * exact(observation.confidence)
            term = mass * risk
        effective += mass
        numerator += term
        terms.append(term)
        factors.append(Attribution(factor=name, status=status, normalized_risk=normalized,
                                   effective_weight=float(mass)))
    coverage = effective / sum(weights.values())
    if coverage < exact(config.min_coverage):
        return Explanation(score=None, category="UNKNOWN", coverage=float(coverage), factors=tuple(factors))
    value = numerator / effective
    thresholds: tuple[tuple[Category, float], ...] = (("CRITICAL", config.critical), ("HIGH", config.high),
                                                      ("MEDIUM", config.medium))
    category: Category = "LOW"
    for label, threshold in thresholds:
        if value >= exact(threshold):
            category = label
            break
    attributed = tuple(f.model_copy(update={"contribution": float(term / effective)})
                       for f, term in zip(factors, terms))
    return Explanation(score=float(value), category=category, coverage=float(coverage), factors=attributed)


class History(Protocol):
    async def append(self, assessment: Assessment) -> None: ...
    async def get(self, organization_id: UUID, assessment_id: UUID) -> Assessment | None: ...


class MockRiskHistory:
    def __init__(self):
        self.rows: deque[Assessment] = deque(maxlen=256)

    async def append(self, assessment: Assessment) -> None:
        self.rows.append(assessment)

    async def get(self, organization_id: UUID, assessment_id: UUID) -> Assessment | None:
        return next((a for a in reversed(self.rows) if a.assessment_id == assessment_id
                     and a.context.organization_id == organization_id), None)


class ReviewVerifier(Protocol):
    async def approved(self, review_ref: UUID, previous: ScoringConfig, proposed: ScoringConfig) -> bool: ...


class RiskEngine:
    def __init__(self, history: History, reviewer: ReviewVerifier | None = None):
        self.history = history
        self._active = (ScoringConfig(), None)
        self._reviewer = reviewer

    async def activate(self, proposed: ScoringConfig, review_ref: UUID) -> None:
        proposed = ScoringConfig.model_validate(proposed.model_dump())
        previous = self._active
        if proposed.version != previous[0].version + 1:
            raise ValueError("Expected the next configuration version")
        if self._reviewer is None or await self._reviewer.approved(review_ref, previous[0], proposed) is not True:
            raise PermissionError("Independent human review required")
        if previous is not self._active:
            raise ValueError("Configuration changed during review")
        self._active = (proposed, review_ref)

    async def assess(self, context: Context, signals: Signals) -> Assessment:
        config, review = self._active
        now = datetime.now(UTC)
        assessment = Assessment(assessment_id=uuid4(), context=context, assessed_at=now,
                                config=config, review_ref=review, signals=signals,
                                explanation=score(signals, config, now))
        await self.history.append(assessment)
        return assessment

    def gateway_port(self, collect: Callable[[Context, InferenceRequest], Awaitable[Signals]]
                     ) -> Callable[[Context, InferenceRequest], Awaitable[Risk]]:
        async def assess_request(context: Context, request: InferenceRequest) -> Risk:
            report = await self.assess(context, await collect(context, request))
            if report.explanation.score is None or report.explanation.category == "UNKNOWN":
                raise ConnectionError("Insufficient usable risk evidence")
            return Risk(score=report.explanation.score, category=report.explanation.category,
                        assessment_id=report.assessment_id, config_version=report.config.version)
        return assess_request
