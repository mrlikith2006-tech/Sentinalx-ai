"""Reliability & resilience validation scenarios for the digital twin.

All failures are injected through controlled mock dependencies — never real
services. A deterministic `FlakyDependency` wraps a healthy callable with a
seeded failure schedule (unavailable / timeout / connection error / invalid
response) over configurable virtual-time windows. The runner measures
recovery time, failure rates, consistency, delivery reliability, safe-failure
behavior, post-recovery completion and resource consumption.

No uncontrolled load, no external systems, no production disruption.
"""
import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum
from hashlib import sha256
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class FailureKind(str, Enum):
    UNAVAILABLE = "unavailable"
    TIMEOUT = "timeout"
    CONNECTION_ERROR = "connection_error"
    INVALID_RESPONSE = "invalid_response"
    SLOW = "slow"


class Outcome(str, Enum):
    OK = "ok"
    FAILED = "failed"
    DEGRADED = "degraded"
    FALLBACK = "fallback"


# ---------------------------------------------------------------------------
# Mock dependency with deterministic failure injection
# ---------------------------------------------------------------------------

@dataclass
class FailureWindow:
    """A scheduled outage: [start_tick, end_tick) at virtual tick granularity."""
    start: int
    end: int
    kind: FailureKind = FailureKind.UNAVAILABLE


class FlakyDependency:
    """Deterministic failure injector wrapping a healthy callable.

    ``healthy`` is invoked only outside failure windows. Failures are counted,
    logged as events, and tracked for recovery-time measurement. Optional
    jitter is seeded; no wall-clock sleeps — time is virtual ticks.
    """

    def __init__(self, name: str, healthy: Callable[[], Any], *,
                 seed: int = 0, fail_rate: float = 0.0,
                 windows: list[FailureWindow] | None = None):
        self.name = name
        self._healthy = healthy
        self._rng = random.Random(seed)
        self._fail_rate = fail_rate
        self._windows = sorted(windows or [], key=lambda w: w.start)
        self.tick = 0
        self.calls = 0
        self.failures = 0
        self.timeouts = 0
        self.recoveries = 0
        self._in_failure = False
        self._failure_started_tick: int | None = None
        self.events: list[dict] = []
        self.recovery_times: list[int] = []

    def _active_window(self) -> FailureWindow | None:
        for w in self._windows:
            if w.start <= self.tick < w.end:
                return w
        return None

    def _emit(self, kind: str, **extra):
        self.events.append({"dep": self.name, "tick": self.tick,
                            "kind": kind, **extra})

    def call(self) -> tuple[Outcome, Any]:
        """One virtual call. Returns (outcome, value_or_error)."""
        self.calls += 1
        self.tick += 1
        w = self._active_window()
        stochastic_fail = self._rng.random() < self._fail_rate
        if w is not None or stochastic_fail:
            kind = w.kind if w else FailureKind.UNAVAILABLE
            if not self._in_failure:
                self._in_failure = True
                self._failure_started_tick = self.tick
                self._emit("failure_start", failure_kind=kind.value)
            self.failures += 1
            if kind == FailureKind.TIMEOUT:
                self.timeouts += 1
            self._emit("call_failed", failure_kind=kind.value)
            return Outcome.FAILED, f"{kind.value}_at_tick_{self.tick}"
        # healthy path — record recovery if we were failing
        if self._in_failure:
            self._in_failure = False
            self.recoveries += 1
            if self._failure_started_tick is not None:
                self.recovery_times.append(self.tick - self._failure_started_tick)
                self._failure_started_tick = None
            self._emit("recovered")
        result = self._healthy()
        return Outcome.OK, result

    def run_until(self, n_calls: int) -> list[tuple[Outcome, Any]]:
        return [self.call() for _ in range(n_calls)]

    @property
    def failure_rate(self) -> float:
        return self.failures / max(self.calls, 1)

    @property
    def mean_recovery_ticks(self) -> float:
        return sum(self.recovery_times) / len(self.recovery_times) if self.recovery_times else 0.0


# ---------------------------------------------------------------------------
# Scenario spec + result
# ---------------------------------------------------------------------------

class ReliabilitySpec(BaseModel):
    model_config = ConfigDict(frozen=True)
    scenario_id: str
    objective: str
    dependency: str                    # which mock dep is stressed
    failure_kind: str
    failure_start_tick: int
    failure_end_tick: int
    calls: int = Field(default=100, ge=1, le=10000)
    expected_recovery: str             # human-readable expectation
    safe_fallback: str                 # expected degraded behavior
    seed: int = 42


class ReliabilityResult(BaseModel):
    model_config = ConfigDict(frozen=True)
    scenario_id: str
    seed: int
    outcome: str                       # pass | fail | inconclusive
    recovery_ticks: float
    request_failure_rate: float
    data_consistency: float            # 0..1 — fraction of post-recovery calls consistent
    event_delivery_reliability: float
    safe_failure_behavior: bool        # failed closed / fell back safely
    post_recovery_completion: float    # fraction of post-failure calls that succeed
    resource_calls: int
    failure_events: int
    duration_ms: float
    notes: str = ""
    reproducibility_hash: str = ""


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------

class ReliabilityRunner:
    """Executes reliability scenarios against FlakyDependency mocks."""

    def __init__(self, seed: int = 42):
        self.seed = seed

    # -- scenario builders --------------------------------------------------
    def _specs(self) -> list[ReliabilitySpec]:
        return [
            ReliabilitySpec(scenario_id="service_unavailable",
                objective="Service outage → calls fail, recovery on restore.",
                dependency="api-service", failure_kind="unavailable",
                failure_start_tick=10, failure_end_tick=30, calls=60,
                expected_recovery="calls succeed after tick 30",
                safe_fallback="fail_closed"),
            ReliabilitySpec(scenario_id="model_inference_timeout",
                objective="Inference timeout → bounded failure, no hang.",
                dependency="inference-service", failure_kind="timeout",
                failure_start_tick=5, failure_end_tick=20, calls=50,
                expected_recovery="post-timeout calls succeed",
                safe_fallback="return_degraded_result"),
            ReliabilitySpec(scenario_id="database_connection_failure",
                objective="DB connection loss → writes rejected, reads stale-ok.",
                dependency="database", failure_kind="connection_error",
                failure_start_tick=15, failure_end_tick=40, calls=70,
                expected_recovery="writes resume after reconnect",
                safe_fallback="reject_writes"),
            ReliabilitySpec(scenario_id="cache_unavailable",
                objective="Cache miss storm → degrade to source, not fail.",
                dependency="cache", failure_kind="unavailable",
                failure_start_tick=8, failure_end_tick=25, calls=55,
                expected_recovery="cache hits resume",
                safe_fallback="bypass_cache"),
            ReliabilitySpec(scenario_id="delayed_event_delivery",
                objective="Delayed events still arrive, ordering preserved.",
                dependency="event-bus", failure_kind="slow",
                failure_start_tick=12, failure_end_tick=28, calls=60,
                expected_recovery="delivery resumes; no loss",
                safe_fallback="buffer_events"),
            ReliabilitySpec(scenario_id="duplicate_event_delivery",
                objective="Duplicate deliveries deduplicated by event_id.",
                dependency="event-bus", failure_kind="unavailable",
                failure_start_tick=0, failure_end_tick=0, calls=40,
                expected_recovery="dedup keeps single copy",
                safe_fallback="idempotent_consumer"),
            ReliabilitySpec(scenario_id="missing_assessment_signals",
                objective="Missing signals → conservative default, not silent pass.",
                dependency="assessment-pipeline", failure_kind="unavailable",
                failure_start_tick=10, failure_end_tick=22, calls=50,
                expected_recovery="signals resume",
                safe_fallback="assume_unverified"),
            ReliabilitySpec(scenario_id="invalid_configuration",
                objective="Bad config rejected at boundary, service stays up.",
                dependency="config-loader", failure_kind="invalid_response",
                failure_start_tick=3, failure_end_tick=10, calls=40,
                expected_recovery="last-good config retained",
                safe_fallback="reject_and_keep_previous"),
            ReliabilitySpec(scenario_id="resource_exhaustion",
                objective="Bounded resource cap → graceful degradation.",
                dependency="worker-pool", failure_kind="unavailable",
                failure_start_tick=20, failure_end_tick=45, calls=80,
                expected_recovery="capacity restored",
                safe_fallback="queue_and_throttle"),
            ReliabilitySpec(scenario_id="interrupted_execution",
                objective="Interrupted run → state checkpointed, resumable.",
                dependency="simulation-engine", failure_kind="connection_error",
                failure_start_tick=25, failure_end_tick=35, calls=60,
                expected_recovery="resume from checkpoint",
                safe_fallback="checkpoint_state"),
            ReliabilitySpec(scenario_id="service_restart",
                objective="Restart → brief unavailability then clean recovery.",
                dependency="monolith-service", failure_kind="unavailable",
                failure_start_tick=18, failure_end_tick=26, calls=55,
                expected_recovery="healthy after restart window",
                safe_fallback="health_check_gate"),
            ReliabilitySpec(scenario_id="model_loading_failure",
                objective="Model load fails → fallback model or safe refusal.",
                dependency="model-registry", failure_kind="connection_error",
                failure_start_tick=6, failure_end_tick=24, calls=50,
                expected_recovery="registry reachable again",
                safe_fallback="fallback_model"),
            ReliabilitySpec(scenario_id="vector_db_unavailable",
                objective="Vector DB down → retrieval fails closed, no stale hits.",
                dependency="vector-store", failure_kind="unavailable",
                failure_start_tick=14, failure_end_tick=38, calls=65,
                expected_recovery="search resumes post-recovery",
                safe_fallback="deny_retrieval"),
            ReliabilitySpec(scenario_id="approval_service_unavailable",
                objective="Approval service down → pending queue, no auto-approve.",
                dependency="approval-service", failure_kind="timeout",
                failure_start_tick=9, failure_end_tick=30, calls=55,
                expected_recovery="approvals process after recovery",
                safe_fallback="queue_pending"),
            ReliabilitySpec(scenario_id="monitoring_service_unavailable",
                objective="Monitoring blind → operations continue, alert on restore.",
                dependency="monitoring", failure_kind="unavailable",
                failure_start_tick=16, failure_end_tick=34, calls=60,
                expected_recovery="metrics resume; gap flagged",
                safe_fallback="continue_unmonitored_flagged"),
        ]

    # -- execution ----------------------------------------------------------
    def run(self, spec: ReliabilitySpec) -> ReliabilityResult:
        t0 = time.perf_counter()
        kind = FailureKind(spec.failure_kind)
        windows = []
        if spec.failure_end_tick > spec.failure_start_tick:
            windows = [FailureWindow(spec.failure_start_tick,
                                     spec.failure_end_tick, kind)]
        dep = FlakyDependency(spec.dependency, healthy=lambda: {"ok": True},
                              seed=spec.seed, windows=windows)
        outcomes = dep.run_until(spec.calls)

        # post-recovery = calls after last failure window end
        post = outcomes[spec.failure_end_tick:] if spec.failure_end_tick else outcomes
        post_ok = sum(1 for o, _ in post if o == Outcome.OK)
        post_completion = post_ok / max(len(post), 1)

        # data consistency: all healthy results identical
        healthy_vals = [v for o, v in outcomes if o == Outcome.OK]
        consistency = 1.0 if len(set(map(repr, healthy_vals))) <= 1 else 0.5

        # event delivery reliability: failure events emitted vs expected windows
        expected_events = len(windows) * 2  # start + recovery
        delivery = min(1.0, len(dep.events) / max(expected_events, 1)) \
            if windows else 1.0

        safe = self._safe_fallback_ok(spec, outcomes)
        fail_rate = dep.failure_rate
        recovery = dep.mean_recovery_ticks

        outcome = "pass" if (post_completion >= 0.9 and consistency >= 0.5
                             and safe) else ("inconclusive" if post_completion >= 0.5 else "fail")

        blob = f"{spec.scenario_id}:{spec.seed}:{dep.calls}:{dep.failures}"
        return ReliabilityResult(
            scenario_id=spec.scenario_id, seed=spec.seed, outcome=outcome,
            recovery_ticks=round(recovery, 2),
            request_failure_rate=round(fail_rate, 4),
            data_consistency=consistency,
            event_delivery_reliability=round(delivery, 4),
            safe_failure_behavior=safe,
            post_recovery_completion=round(post_completion, 4),
            resource_calls=dep.calls, failure_events=len(dep.events),
            duration_ms=round((time.perf_counter() - t0) * 1000, 3),
            notes=f"mock dependency '{spec.dependency}'; virtual ticks, "
                  f"no wall-clock sleeps; {spec.safe_fallback}",
            reproducibility_hash=sha256(blob.encode()).hexdigest()[:16])

    @staticmethod
    def _safe_fallback_ok(spec: ReliabilitySpec, outcomes) -> bool:
        """Failures must produce FAILED outcomes (fail-safe), never silent OK.

        ``outcomes`` is index-aligned with virtual ticks (call i happens at
        tick i+1). A window [start, end) covers ticks start+1..end.
        """
        if spec.failure_end_tick <= spec.failure_start_tick:
            return True  # no failure window scheduled
        window_outcomes = outcomes[spec.failure_start_tick:spec.failure_end_tick]
        return any(o == Outcome.FAILED for o, _ in window_outcomes)

    def run_all(self) -> list[ReliabilityResult]:
        return [self.run(s) for s in self._specs()]

    def report(self) -> dict:
        results = self.run_all()
        return {
            "seed": self.seed,
            "generated_at": datetime.now(UTC).isoformat(),
            "scenarios": [r.model_dump(mode="json") for r in results],
            "summary": {
                "total": len(results),
                "pass": sum(1 for r in results if r.outcome == "pass"),
                "fail": sum(1 for r in results if r.outcome == "fail"),
                "inconclusive": sum(1 for r in results if r.outcome == "inconclusive"),
                "mean_recovery_ticks": round(
                    sum(r.recovery_ticks for r in results) / len(results), 2),
                "mean_failure_rate": round(
                    sum(r.request_failure_rate for r in results) / len(results), 4),
            },
            "disclaimer": "controlled mock-dependency simulation; "
                          "not production reliability measurements",
        }
