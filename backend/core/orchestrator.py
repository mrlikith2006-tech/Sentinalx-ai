"""Bounded, internal defensive workflow runner. No provider or policy mutation ports."""
import asyncio
from dataclasses import dataclass
from types import MappingProxyType
from uuid import UUID, uuid4

from backend.contracts.runtime_agents import (
    Aggregator,
    Finding,
    Message,
    Oversight,
    Role,
    RuntimeAgent,
    Signal,
    Task,
    TransientAgentError,
    WorkflowContext,
)
from backend.core.workflow_store import Step, WorkflowStore

DEPENDENCIES = MappingProxyType({
    Role.THREAT: (), Role.BEHAVIOR: (), Role.PRIVACY: (),
    Role.GRAPH: (Role.THREAT, Role.BEHAVIOR), Role.RAG: (Role.PRIVACY,),
    Role.AUTH: (Role.THREAT, Role.BEHAVIOR, Role.GRAPH, Role.PRIVACY, Role.RAG),
    Role.EXPLAIN: (Role.AUTH,), Role.AUDIT: (Role.EXPLAIN, Role.AUTH),
})


class MockUnavailableAgent:
    async def start(self) -> None:
        pass

    async def stop(self) -> None:
        pass

    async def assess(self, task: Task) -> Finding:
        return Finding(signal=Signal.UNAVAILABLE)


class ConservativeAggregation:
    def combine(self, findings: tuple[Message, ...]) -> Signal:
        for signal in (Signal.BLOCK, Signal.UNAVAILABLE, Signal.REVIEW):
            if any(message.finding.signal == signal for message in findings):
                return signal
        return Signal.CLEAR


@dataclass(frozen=True)
class Limits:
    workflows: int = 8
    concurrent_tasks: int = 4
    retries: int = 1
    task_seconds: float = 2
    workflow_seconds: float = 20

    def __post_init__(self):
        if not (1 <= self.workflows <= 128 and 1 <= self.concurrent_tasks <= 64
                and 0 <= self.retries <= 2 and 0 < self.task_seconds <= 60
                and 0 < self.workflow_seconds <= 300):
            raise ValueError("Invalid workflow limits")


@dataclass(frozen=True)
class Run:
    workflow_id: UUID
    completion: asyncio.Task[str]


class Orchestrator:
    def __init__(self, store: WorkflowStore, oversight: Oversight | None = None,
                 limits: Limits = Limits(), aggregator: Aggregator | None = None):
        self.store = store
        self.oversight = oversight
        self.limits = limits
        self.aggregator = aggregator or ConservativeAggregation()
        self._slots = asyncio.Semaphore(limits.concurrent_tasks)
        self._agents: dict[Role, RuntimeAgent] = {}
        self._started: list[RuntimeAgent] = []
        self._active: dict[tuple[UUID, UUID], asyncio.Task[str]] = {}
        self._state = "new"

    def register(self, capability: Role, agent: RuntimeAgent) -> None:
        if self._state != "new" or not isinstance(capability, Role) or capability in self._agents:
            raise ValueError("Registration closed or invalid")
        if any(existing is agent for existing in self._agents.values()):
            raise ValueError("One adapter instance per capability")
        self._agents[capability] = agent

    async def start(self) -> None:
        if self._state != "new":
            raise RuntimeError("Engine already started")
        self._state = "starting"
        try:
            for role in Role:
                agent = self._agents.setdefault(role, MockUnavailableAgent())
                self._started.append(agent)
                async with asyncio.timeout(self.limits.task_seconds):
                    await agent.start()
            self._state = "ready"
        except BaseException:
            await self.close()
            raise

    async def close(self) -> None:
        self._state = "closing"
        tasks = list(self._active.values())
        for task in tasks:
            if not task.cancelling():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        errors = []
        while self._started:
            try:
                async with asyncio.timeout(self.limits.task_seconds):
                    await self._started.pop().stop()
            except Exception as exc:  # noqa: BLE001 - isolate failing agents and finish lifecycle cleanup
                errors.append(exc)
        self._state = "closed"
        if errors:
            raise ExceptionGroup("Runtime agent shutdown failed", errors)

    async def submit(self, context: WorkflowContext) -> Run:
        if self._state != "ready" or len(self._active) >= self.limits.workflows:
            raise RuntimeError("Workflow engine unavailable or at capacity")
        workflow_id = uuid4()
        key = (context.organization_id, workflow_id)
        task = asyncio.create_task(self._execute(workflow_id, context))
        self._active[key] = task
        task.add_done_callback(lambda _: self._active.pop(key, None))
        try:
            await asyncio.sleep(0)
        except asyncio.CancelledError:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            raise
        return Run(workflow_id, task)

    def cancel(self, organization_id: UUID, workflow_id: UUID) -> bool:
        task = self._active.get((organization_id, workflow_id))
        return task.cancel() if task and not task.done() and not task.cancelling() else False

    async def _execute(self, workflow_id: UUID, context: WorkflowContext) -> str:
        findings: dict[Role, Message] = {}
        sequence = 0
        lock = asyncio.Lock()

        async def record(state: str, role: Role | None = None, attempt: int = 0,
                         signal: Signal | None = None) -> None:
            nonlocal sequence
            async with lock, asyncio.timeout(self.limits.task_seconds):
                sequence += 1
                await self.store.append(Step.new(workflow_id, context, sequence, state, role, attempt, signal))

        async def route(role: Role) -> None:
            upstream = tuple(findings[r] for r in DEPENDENCIES[role])
            if role in (Role.RAG, Role.GRAPH) and any(
                m.finding.signal in (Signal.BLOCK, Signal.UNAVAILABLE) for m in upstream
            ):
                findings[role] = Message(role, Finding(signal=Signal.BLOCK), withheld=True)
                await record("withheld", role, signal=Signal.BLOCK)
                return
            attempts = 1 if role in (Role.AUTH, Role.AUDIT) else self.limits.retries + 1
            async with self._slots:
                for attempt in range(1, attempts + 1):
                    await record("dispatched", role, attempt)
                    try:
                        async with asyncio.timeout(self.limits.task_seconds):
                            result = await self._agents[role].assess(Task(workflow_id, context, role, upstream, attempt))
                            finding = Finding.model_validate(result)
                    except TransientAgentError:
                        if attempt < attempts:
                            await record("retry", role, attempt)
                            continue
                        finding = Finding(signal=Signal.UNAVAILABLE)
                    except Exception:  # noqa: BLE001 - isolate failing agents and finish lifecycle cleanup
                        finding = Finding(signal=Signal.UNAVAILABLE)
                    findings[role] = Message(role, finding)
                    await record("reported", role, attempt, finding.signal)
                    return

        async def wave(*roles: Role) -> None:
            async with asyncio.TaskGroup() as group:
                for role in roles:
                    group.create_task(route(role))

        state = "failed"
        try:
            async with asyncio.timeout(self.limits.workflow_seconds):
                await record("running")
                await wave(Role.THREAT, Role.BEHAVIOR, Role.PRIVACY)
                await wave(Role.GRAPH, Role.RAG)
                evidence = tuple(findings[r] for r in DEPENDENCIES[Role.AUTH])
                # Deployment-specific aggregation may tighten, never weaken, the baseline.
                baseline = ConservativeAggregation().combine(evidence)
                proposed = Signal(self.aggregator.combine(evidence))
                blocked = any(s in (Signal.BLOCK, Signal.UNAVAILABLE) for s in (baseline, proposed))
                if not blocked and Signal.REVIEW in (baseline, proposed):
                    await record("awaiting_review")
                    reviewed = False
                    if self.oversight is not None:
                        async with asyncio.timeout(self.limits.task_seconds):
                            reviewed = await self.oversight.reviewed(workflow_id, context, evidence)
                    blocked = reviewed is not True
                    await record("review_rejected" if blocked else "review_confirmed")
                if blocked:
                    findings[Role.AUTH] = Message(Role.AUTH, Finding(signal=Signal.BLOCK), withheld=True)
                    await record("withheld", Role.AUTH, signal=Signal.BLOCK)
                else:
                    await route(Role.AUTH)
                await route(Role.EXPLAIN)
                await route(Role.AUDIT)
                state = ("completed" if all(findings[r].finding.signal == Signal.CLEAR
                         for r in (Role.AUTH, Role.EXPLAIN, Role.AUDIT)) else "blocked")
        except TimeoutError:
            state = "timed_out"
        except asyncio.CancelledError:
            state = "cancelled"
            raise
        finally:
            await record(state)
        return state
