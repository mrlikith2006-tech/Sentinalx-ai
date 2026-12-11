"""QA tests for the bounded runtime orchestrator (Phase 1).

Focus: lifecycle guards, conservative aggregation that cannot be weakened,
withholding on upstream failure, and explicit terminal states.
"""

from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest

from backend.contracts.runtime_agents import (
    Finding,
    Role,
    Signal,
    Task,
    WorkflowContext,
)
from backend.core.orchestrator import (
    ConservativeAggregation,
    Limits,
    MockUnavailableAgent,
    Orchestrator,
)
from backend.core.workflow_store import MockWorkflowStore

pytestmark = [pytest.mark.unit]


def context() -> WorkflowContext:
    return WorkflowContext(organization_id=uuid4(), request_id=uuid4(),
                           agent_ref=uuid4(), evidence_ref=uuid4())


class ClearAgent:
    def __init__(self, signal: Signal = Signal.CLEAR):
        self.signal = signal
        self.tasks: list[Task] = []

    async def start(self) -> None:
        pass

    async def stop(self) -> None:
        pass

    async def assess(self, task: Task) -> Finding:
        self.tasks.append(task)
        return Finding(signal=self.signal)


class FlakyAgent(ClearAgent):
    def __init__(self, failures: int):
        super().__init__()
        self.failures = failures
        self.calls = 0

    async def assess(self, task: Task) -> Finding:
        self.calls += 1
        if self.calls <= self.failures:
            from backend.contracts.runtime_agents import TransientAgentError
            raise TransientAgentError("transient")
        return await super().assess(task)


class TestLimitsAndRegistration:
    @pytest.mark.parametrize(
        "kwargs",
        [
            {"workflows": 0}, {"workflows": 129}, {"concurrent_tasks": 0},
            {"concurrent_tasks": 65}, {"retries": -1}, {"retries": 3},
            {"task_seconds": 0}, {"task_seconds": 61},
            {"workflow_seconds": 0}, {"workflow_seconds": 301},
        ],
    )
    def test_invalid_limits_rejected(self, kwargs: dict) -> None:
        with pytest.raises(ValueError):
            Limits(**kwargs)

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"workflows": 1, "concurrent_tasks": 1, "retries": 0,
             "task_seconds": 0.1, "workflow_seconds": 1},
            {"workflows": 128, "concurrent_tasks": 64, "retries": 2,
             "task_seconds": 60, "workflow_seconds": 300},
        ],
    )
    def test_boundary_limits_accepted(self, kwargs: dict) -> None:
        assert Limits(**kwargs)

    async def test_submit_requires_ready_state(self) -> None:
        engine = Orchestrator(MockWorkflowStore())
        with pytest.raises(RuntimeError):
            await engine.submit(context())
        await engine.start()
        await engine.close()
        with pytest.raises(RuntimeError):
            await engine.submit(context())

    async def test_registration_rules(self) -> None:
        engine = Orchestrator(MockWorkflowStore())
        agent = ClearAgent()
        engine.register(Role.THREAT, agent)
        with pytest.raises(ValueError):
            engine.register(Role.THREAT, ClearAgent())  # duplicate capability
        with pytest.raises(ValueError):
            engine.register(Role.BEHAVIOR, agent)  # same instance twice
        with pytest.raises(ValueError):
            engine.register("not-a-role", ClearAgent())  # type: ignore[arg-type]
        await engine.start()
        with pytest.raises(ValueError):
            engine.register(Role.GRAPH, ClearAgent())  # closed after start
        await engine.close()


class TestWorkflowOutcomes:
    async def test_all_clear_agents_complete(self) -> None:
        engine = Orchestrator(MockWorkflowStore())
        for role in Role:
            engine.register(role, ClearAgent())
        await engine.start()
        try:
            run = await engine.submit(context())
            assert await run.completion == "completed"
        finally:
            await engine.close()

    async def test_unregistered_agents_block_workflow(self) -> None:
        engine = Orchestrator(MockWorkflowStore())  # all MockUnavailableAgent
        await engine.start()
        try:
            run = await engine.submit(context())
            assert await run.completion == "blocked"
        finally:
            await engine.close()

    async def test_upstream_block_withholds_dependent_roles(self) -> None:
        engine = Orchestrator(MockWorkflowStore(), limits=Limits(task_seconds=5))
        engine.register(Role.THREAT, ClearAgent(Signal.BLOCK))
        engine.register(Role.PRIVACY, ClearAgent(Signal.BLOCK))
        for role in (Role.BEHAVIOR, Role.AUTH, Role.EXPLAIN, Role.AUDIT):
            engine.register(role, ClearAgent())
        # GRAPH depends on THREAT+BEHAVIOR; RAG depends on PRIVACY —
        # both must be withheld without ever being dispatched.
        graph_agent = ClearAgent()
        rag_agent = ClearAgent()
        engine.register(Role.GRAPH, graph_agent)
        engine.register(Role.RAG, rag_agent)
        await engine.start()
        try:
            run = await engine.submit(context())
            assert await run.completion == "blocked"
            assert graph_agent.tasks == [] and rag_agent.tasks == []
        finally:
            await engine.close()

    async def test_conservative_baseline_cannot_be_weakened(self) -> None:
        class LenientAggregator:
            def combine(self, findings: tuple) -> Signal:
                return Signal.CLEAR  # tries to override BLOCK evidence

        engine = Orchestrator(MockWorkflowStore(), aggregator=LenientAggregator(),
                              limits=Limits(task_seconds=5))
        for role in Role:
            engine.register(role, ClearAgent(Signal.BLOCK if role == Role.THREAT
                                             else Signal.CLEAR))
        await engine.start()
        try:
            run = await engine.submit(context())
            assert await run.completion == "blocked"
        finally:
            await engine.close()

    async def test_review_required_when_not_blocked(self) -> None:
        class ReviewSignal(ClearAgent):
            async def assess(self, task: Task) -> Finding:
                return Finding(signal=Signal.REVIEW)

        class RejectOversight:
            async def reviewed(self, *args: object) -> bool:
                return False

        engine = Orchestrator(MockWorkflowStore(), oversight=RejectOversight(),
                              limits=Limits(task_seconds=5))
        for role in (Role.THREAT, Role.BEHAVIOR, Role.PRIVACY):
            engine.register(role, ReviewSignal())
        for role in (Role.GRAPH, Role.RAG, Role.AUTH, Role.EXPLAIN, Role.AUDIT):
            engine.register(role, ClearAgent())
        await engine.start()
        try:
            run = await engine.submit(context())
            assert await run.completion == "blocked"
        finally:
            await engine.close()

    async def test_retry_on_transient_error(self) -> None:
        engine = Orchestrator(MockWorkflowStore(), limits=Limits(retries=2, task_seconds=5))
        flaky = FlakyAgent(failures=2)
        engine.register(Role.THREAT, flaky)
        for role in Role:
            if role != Role.THREAT:
                engine.register(role, ClearAgent())
        await engine.start()
        try:
            run = await engine.submit(context())
            assert await run.completion == "completed"
            assert flaky.calls == 3
        finally:
            await engine.close()

    async def test_auth_and_audit_never_retry(self) -> None:
        class AlwaysTransient(FlakyAgent):
            async def assess(self, task: Task) -> Finding:
                self.calls += 1
                from backend.contracts.runtime_agents import TransientAgentError
                raise TransientAgentError("always")

        engine = Orchestrator(MockWorkflowStore(), limits=Limits(retries=2, task_seconds=5))
        auth_agent = AlwaysTransient(0)
        engine.register(Role.AUTH, auth_agent)
        for role in Role:
            if role != Role.AUTH:
                engine.register(role, ClearAgent())
        await engine.start()
        try:
            run = await engine.submit(context())
            assert await run.completion == "blocked"
            assert auth_agent.calls == 1  # AUTH gets exactly one attempt
        finally:
            await engine.close()

    async def test_cancel_active_workflow(self) -> None:
        class SlowAgent(ClearAgent):
            async def assess(self, task: Task) -> Finding:
                await asyncio.sleep(0.3)
                return await super().assess(task)

        engine = Orchestrator(MockWorkflowStore(), limits=Limits(task_seconds=5))
        engine.register(Role.THREAT, SlowAgent())
        for role in Role:
            if role != Role.THREAT:
                engine.register(role, ClearAgent())
        await engine.start()
        try:
            ctx = context()
            run = await engine.submit(ctx)
            assert engine.cancel(ctx.organization_id, run.workflow_id) is True
            assert engine.cancel(ctx.organization_id, run.workflow_id) is False
            assert engine.cancel(uuid4(), run.workflow_id) is False
            with pytest.raises(asyncio.CancelledError):
                await run.completion
        finally:
            await engine.close()

    async def test_store_scopes_history_by_organization(self) -> None:
        store = MockWorkflowStore()
        engine = Orchestrator(store, limits=Limits(task_seconds=5))
        for role in Role:
            engine.register(role, ClearAgent())
        await engine.start()
        try:
            ctx = context()
            run = await engine.submit(ctx)
            await run.completion
            assert await store.history(ctx.organization_id, run.workflow_id)
            assert await store.history(uuid4(), run.workflow_id) == ()
        finally:
            await engine.close()

    async def test_close_cancels_active_and_stops_agents(self) -> None:
        stopped: list[Role] = []

        class TrackingAgent(ClearAgent):
            def __init__(self, role: Role):
                super().__init__()
                self.role = role

            async def stop(self) -> None:
                stopped.append(self.role)

        engine = Orchestrator(MockWorkflowStore(), limits=Limits(task_seconds=5))
        for role in Role:
            engine.register(role, TrackingAgent(role))
        await engine.start()
        run = await engine.submit(context())
        await engine.close()
        assert run.completion.cancelled() or run.completion.done()
        assert set(stopped) == set(Role)
