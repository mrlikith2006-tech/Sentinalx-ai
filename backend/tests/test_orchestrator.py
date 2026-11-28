import asyncio
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from backend.contracts.runtime_agents import (
    Finding,
    Role,
    Signal,
    TransientAgentError,
    WorkflowContext,
)
from backend.core.orchestrator import Limits, Orchestrator
from backend.core.workflow_store import MockWorkflowStore


def context():
    return WorkflowContext(organization_id=uuid4(), request_id=uuid4(), agent_ref=uuid4(), evidence_ref=uuid4())


def setup(**kwargs):
    engine = Orchestrator(MockWorkflowStore(), **kwargs)
    agents = {}
    for role in Role:
        agent = Mock(start=AsyncMock(), stop=AsyncMock(),
                     assess=AsyncMock(return_value=Finding(signal=Signal.CLEAR)))
        engine.register(role, agent)
        agents[role] = agent
    return engine, agents


async def execute(engine):
    ctx = context()
    await engine.start()
    try:
        with pytest.raises(ValueError):
            engine.register(Role.AUTH, Mock())
        run = await engine.submit(ctx)
        result = await run.completion
        return result, await engine.store.history(ctx.organization_id, run.workflow_id)
    finally:
        await engine.close()


def test_routing_retry_and_trace():
    engine, agents = setup()
    agents[Role.THREAT].assess.side_effect = [TransientAgentError(), Finding(signal=Signal.CLEAR)]
    result, history = asyncio.run(execute(engine))
    assert result == "completed"
    assert any(s.state == "retry" and s.role == Role.THREAT for s in history)
    assert [s.sequence for s in history] == list(range(1, len(history) + 1))
    inputs = agents[Role.AUTH].assess.await_args.args[0].upstream
    assert {m.sender for m in inputs} == {Role.THREAT, Role.BEHAVIOR, Role.GRAPH, Role.PRIVACY, Role.RAG}
    for agent in agents.values():
        agent.start.assert_awaited_once()
        agent.stop.assert_awaited_once()


@pytest.mark.parametrize("signal", [Signal.UNAVAILABLE, Signal.BLOCK])
def test_aggregator_cannot_override_veto(signal):
    engine, agents = setup(aggregator=Mock(combine=Mock(return_value=Signal.CLEAR)))
    agents[Role.PRIVACY].assess.return_value = Finding(signal=signal)
    result, _ = asyncio.run(execute(engine))
    assert result == "blocked"
    agents[Role.RAG].assess.assert_not_awaited()
    agents[Role.AUTH].assess.assert_not_awaited()
    agents[Role.AUDIT].assess.assert_awaited_once()


@pytest.mark.parametrize("reviewed", [True, False])
def test_checkpoint_does_not_override_authorization(reviewed):
    reviewer = Mock(reviewed=AsyncMock(return_value=reviewed))
    engine, agents = setup(oversight=reviewer)
    agents[Role.THREAT].assess.return_value = Finding(signal=Signal.REVIEW)
    agents[Role.AUTH].assess.return_value = Finding(signal=Signal.BLOCK)
    result, history = asyncio.run(execute(engine))
    assert result == "blocked"
    assert agents[Role.AUTH].assess.await_count == int(reviewed)
    assert any(s.state == "awaiting_review" for s in history)
    reviewer.reviewed.assert_awaited_once()


def test_invalid_agent_response_and_no_retry_for_authorization():
    engine, agents = setup()
    agents[Role.AUTH].assess.side_effect = TransientAgentError()
    agents[Role.EXPLAIN].assess.return_value = {"signal": Signal.CLEAR, "new_permission": "synthetic"}
    result, history = asyncio.run(execute(engine))
    assert result == "blocked"
    agents[Role.AUTH].assess.assert_awaited_once()
    assert any(s.role == Role.EXPLAIN and s.signal == Signal.UNAVAILABLE for s in history)


@pytest.mark.parametrize("cancel", [True, False])
def test_capacity_timeout_and_cancellation(cancel):
    async def scenario():
        engine, agents = setup(limits=Limits(workflows=1, concurrent_tasks=1,
                                             task_seconds=1, workflow_seconds=0.1))
        entered = asyncio.Event()
        stopped = asyncio.Event()

        async def busy(task):
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        agents[Role.THREAT].assess.side_effect = busy
        ctx = context()
        await engine.start()
        try:
            run = await engine.submit(ctx)
            await asyncio.wait_for(entered.wait(), 1)
            with pytest.raises(RuntimeError):
                await engine.submit(ctx)
            assert not engine.cancel(uuid4(), run.workflow_id)
            if cancel:
                assert engine.cancel(ctx.organization_id, run.workflow_id)
                with pytest.raises(asyncio.CancelledError):
                    await run.completion
            else:
                assert await run.completion == "timed_out"
            trace = await engine.store.history(ctx.organization_id, run.workflow_id)
            assert trace[-1].state == ("cancelled" if cancel else "timed_out")
            assert stopped.is_set()
            agents[Role.AUTH].assess.assert_not_awaited()
        finally:
            await engine.close()

    asyncio.run(scenario())
