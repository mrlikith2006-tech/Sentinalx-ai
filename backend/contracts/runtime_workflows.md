# Runtime defensive assessment workflow

The eight runtime roles in runtime_agents.py are application service capabilities. Repository coding agents retain their existing ownership. The backend schedules assessments and records their outcomes. The central security gateway remains the enforcement point for inference.

## Registration and execution

Pass an orchestrator_factory to create_app. The factory receives the application's WorkflowStore and returns an Orchestrator with deployment-selected adapters registered using register(Role, adapter). Each adapter implements start, assess and stop. Registration closes when startup begins. Missing roles receive a MockUnavailableAgent that reports unavailable. Never load adapters or select routes from client content.

A trusted backend caller supplies WorkflowContext with an organization and subject from verified identity, the correlated request ID, and an opaque evidence reference. Agents receive a frozen task with only that context and their dependencies' findings. They return a typed signal and optional evidence reference. Service owners enforce workload permissions and organization scope when resolving references.

```python
engine = app.state.orchestrator
run = await engine.submit(context)
outcome = await run.completion
trace = await engine.store.history(context.organization_id, run.workflow_id)
```

Threat, behavioral and privacy checks run concurrently. Graph analysis consumes threat and behavioral findings. RAG assessment consumes privacy findings. A blocking or unavailable dependency withholds its graph or RAG task. The runner marks withheld messages explicitly. The independent authorization adapter receives the five assessment findings. Explainability consumes the authorization outcome, and audit consumes the explanation and authorization outcomes. No task can add graph edges, register capabilities, change policy or dispatch providers through the task interface.

## Conflicts and oversight

Block and unavailable signals veto progression to authorization. Review requires explicit confirmation from a separately configured Oversight adapter for the exact workflow, context and findings. A missing reviewer withholds authorization. A reviewer timeout terminates the workflow. The independent authorization adapter still has to return clear. An authorization request for additional review leaves the workflow blocked. Completed means all required stages concluded satisfactorily. It confers no execution grant. A custom aggregator may add a veto or require review.

Defaults per process are eight active workflows, four concurrent agent calls, two seconds per call and twenty seconds per workflow. One retry is available only for an explicit replay-safe TransientAgentError from an assessment or explanation adapter. Authorization and audit run at most once. Cancellation uses engine.cancel(organization_id, workflow_id); parent deadlines and shutdown cancel and join child tasks. In-process adapters must cooperate with cancellation. Isolate untrusted or compute-intensive implementations behind separately constrained services.

## Persistence and recovery

Apply Alembic revision 0003 and grant the runtime role SELECT and INSERT on workflow_steps. Each transition is committed independently with organization, workflow, request, subject, source evidence, sequence, role, attempt, signal and UTC time. The last transition gives the recorded state. Logs contain references and findings, with no prompts or credentials. A storage error prevents successful completion. Development without PostgreSQL uses a bounded mock history. Production requires a database to start the engine.

Execution is owned by one process. PostgreSQL history survives restarts, but a process crash can leave an unfinished trace. There is no automatic replay or cross-worker cancellation. A human checkpoint is bounded by the active execution deadline. Long-lived approvals and distributed scheduling require separate integrations. The fixed dependency graph, bounded task groups and append-only state are implemented directly with asyncio.
