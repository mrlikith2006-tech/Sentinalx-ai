"""Shared execution base for the independent runtime intelligence agents."""
from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ml_engine.multi_agent.contracts import (
    AgentAssessment,
    AgentContext,
    AgentEvidence,
    AgentRole,
    AgentStatus,
    Freshness,
    RiskLabel,
    content_hash,
    risk_label_for,
    sanitize_code,
    utc_now,
)

_FUTURE_TOLERANCE_SECONDS = 1.0


class AgentConfigurationError(ValueError):
    """An agent configuration is internally inconsistent."""


class AgentRuntimeConfig(BaseModel):
    """Bounds and thresholds shared by every agent implementation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    agent_id: str = Field(min_length=1, max_length=96)
    role: AgentRole
    model_id: str = Field(default="runtime-agent", min_length=1, max_length=128)
    model_version: str = Field(default="1.0.0", min_length=1, max_length=64)
    max_age_seconds: float = Field(default=300.0, gt=0.0, le=86_400.0)
    max_evidence: int = Field(default=8, ge=1, le=32)
    min_confidence: float = Field(default=0.45, ge=0.0, le=1.0)
    low_threshold: float = Field(default=0.35, gt=0.0, lt=1.0)
    high_threshold: float = Field(default=0.75, gt=0.0, lt=1.0)

    @model_validator(mode="after")
    def _ordered(self) -> AgentRuntimeConfig:
        if not self.low_threshold < self.high_threshold:
            raise ValueError("low_threshold must be below high_threshold")
        return self


@runtime_checkable
class AssessmentAgent(Protocol):
    """Standardized interface implemented by every runtime agent."""

    agent_id: str
    role: AgentRole

    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def assess(self, request: BaseModel, context: AgentContext) -> AgentAssessment: ...


def check_freshness(
    observed_at: datetime | None,
    *,
    as_of: datetime,
    max_age_seconds: float,
) -> Freshness:
    """Classify evidence freshness without trusting a caller-supplied flag."""
    if observed_at is None:
        return Freshness.UNKNOWN
    observed = observed_at.astimezone(UTC)
    reference = as_of.astimezone(UTC)
    if observed > reference and (observed - reference).total_seconds() > _FUTURE_TOLERANCE_SECONDS:
        return Freshness.FUTURE
    age = (reference - observed).total_seconds()
    if age > max_age_seconds:
        return Freshness.STALE
    return Freshness.FRESH


class BaseAssessmentAgent:
    """Timeout-bounded, exception-isolating implementation base.

    The synchronous evaluation runs in a worker thread so a bounded wall-clock
    timeout is possible even for CPU-bound work. The thread cannot be killed;
    input and output limits bound the work it can perform.
    """

    role: AgentRole

    def __init__(
        self,
        config: AgentRuntimeConfig,
        *,
        clock: Any = utc_now,
    ) -> None:
        if config.role is not self.role:
            raise AgentConfigurationError("agent configuration role does not match")
        self.config = config
        self.agent_id = config.agent_id
        self._clock = clock
        self._started = False

    async def start(self) -> None:
        self._started = True

    async def stop(self) -> None:
        self._started = False

    def info(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "role": self.role.value,
            "model_id": self.config.model_id,
            "model_version": self.config.model_version,
            "max_age_seconds": self.config.max_age_seconds,
            "max_evidence": self.config.max_evidence,
            "min_confidence": self.config.min_confidence,
            "advisory": True,
            "authorization_effect": "none",
            "can_block": False,
            "can_execute_tools": False,
            "can_modify_policy": False,
        }

    async def assess(
        self, request: BaseModel, context: AgentContext
    ) -> AgentAssessment:
        started = time.perf_counter()
        timeout = max(0.001, context.remaining_seconds())
        if context.expired():
            return self.failure(
                request,
                context,
                AgentStatus.TIMEOUT,
                reasons=("agent_deadline_exceeded",),
            )
        try:
            assessment = await asyncio.wait_for(
                asyncio.to_thread(self._assess_sync, request, context),
                timeout=timeout,
            )
        except TimeoutError:
            return self.failure(
                request,
                context,
                AgentStatus.TIMEOUT,
                reasons=("agent_execution_timeout",),
            )
        except Exception:  # noqa: BLE001 - isolate an untrusted agent failure
            return self.failure(
                request,
                context,
                AgentStatus.ERROR,
                reasons=("agent_execution_error",),
            )
        elapsed = max(0.0, (time.perf_counter() - started) * 1_000.0)
        payload = assessment.model_dump(mode="json")
        payload["elapsed_ms"] = elapsed
        return AgentAssessment.model_validate(payload)

    def _assess_sync(
        self, request: BaseModel, context: AgentContext
    ) -> AgentAssessment:
        started = time.perf_counter()
        observed_at = getattr(request, "observed_at", None)
        freshness = check_freshness(
            observed_at,
            as_of=context.as_of,
            max_age_seconds=context.max_age_seconds,
        )
        if freshness is not Freshness.FRESH:
            return self.failure(
                request,
                context,
                AgentStatus.STALE,
                reasons=(
                    "evidence_future" if freshness is Freshness.FUTURE else "evidence_stale",
                ),
                freshness=freshness,
            )
        assessment = self._evaluate(request, context)
        payload = assessment.model_dump(mode="json")
        payload["elapsed_ms"] = max(0.0, (time.perf_counter() - started) * 1_000.0)
        return AgentAssessment.model_validate(payload)

    def _evaluate(
        self, request: BaseModel, context: AgentContext
    ) -> AgentAssessment:
        raise NotImplementedError

    def ok(
        self,
        request: BaseModel,
        context: AgentContext,
        *,
        risk: float,
        confidence: float,
        evidence: tuple[AgentEvidence, ...],
        reasons: tuple[str, ...],
    ) -> AgentAssessment:
        risk = max(0.0, min(1.0, float(risk)))
        confidence = max(0.0, min(1.0, float(confidence)))
        label = risk_label_for(
            risk,
            low=self.config.low_threshold,
            high=self.config.high_threshold,
        )
        if confidence < self.config.min_confidence:
            label = RiskLabel.UNKNOWN
        observed_at = getattr(request, "observed_at", None)
        return AgentAssessment(
            agent_id=self.agent_id,
            role=self.role,
            status=AgentStatus.OK,
            risk_score=risk,
            confidence=confidence,
            label=label,
            freshness=Freshness.FRESH,
            observed_at=observed_at,
            assessed_at=self._clock(),
            evidence=evidence[: context.max_evidence],
            reasons=tuple(sanitize_code(item) for item in reasons[:16]),
            source_hash=content_hash(request.model_dump(mode="json")),
            model_id=self.config.model_id,
            model_version=self.config.model_version,
        )

    def failure(
        self,
        request: BaseModel,
        context: AgentContext,
        status: AgentStatus,
        *,
        reasons: tuple[str, ...],
        freshness: Freshness | None = None,
    ) -> AgentAssessment:
        observed_at = getattr(request, "observed_at", None)
        actual_freshness = freshness or check_freshness(
            observed_at,
            as_of=context.as_of,
            max_age_seconds=context.max_age_seconds,
        )
        return AgentAssessment(
            agent_id=self.agent_id,
            role=self.role,
            status=status,
            label=RiskLabel.UNKNOWN,
            freshness=actual_freshness,
            observed_at=observed_at,
            assessed_at=self._clock(),
            reasons=tuple(sanitize_code(item) for item in reasons[:16]),
            source_hash=content_hash(request.model_dump(mode="json")),
            model_id=self.config.model_id,
            model_version=self.config.model_version,
        )
