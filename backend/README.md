# Gateway foundation

Run from the repository root using Python 3.12.

```sh
python -m pip install --require-hashes -r backend/requirements.lock
python -m uvicorn backend.main:app --host 127.0.0.1 --no-access-log --timeout-graceful-shutdown 10
```

Open /docs for interactive OpenAPI documentation. /health and /health/live report process health. /health/ready reports whether the gateway foundation has initialized. The default inference adapter rejects authenticated requests with 503 until a verifier is connected. The factory accepts a typed Gateway implementation for injection.

Environment settings are read at app creation. SENTINEL_ENVIRONMENT accepts development (default), testing or production. SENTINEL_REQUESTS_PER_MINUTE controls the shared fixed-window limit per worker for /v1 HTTP traffic (default 60). Configure a shared limiter for multiworker deployment.

For a local dashboard demo, configure SENTINEL_DASHBOARD_TOKEN and SENTINEL_DASHBOARD_ORGANIZATION_ID. Production uses the injected DashboardAccess verifier. See the [event protocol](contracts/event_protocol.md) for WebSocket filtering, authentication, Redis channels and delivery guarantees.

Install backend/requirements-test.txt and run `python -m pytest backend/tests`. Tests use synthetic credentials and application-local state. Build the container from the repository root with `docker build -f backend/Dockerfile .`.

See [Persistence contract](contracts/persistence.md) for migration, database role, synthetic seed, health cache, retention and isolated integration-test instructions. Production readiness now requires PostgreSQL at the expected migration revision.

## Inference coordination

POST /v1/inference accepts validated user messages, a model alias, an optional agent reference and optional retrieval references. An identity adapter derives the organization and agent from the bearer credential. A supplied agent reference must match. The gateway executes security, privacy, optional RAG reference checks and risk scoring before requesting independent authorization. RAG assessment only clears references. Any provider adapter must enforce those exact references and model alias during approved processing.

Implement the async call signatures in backend/contracts/gateway.py and inject SecurityGateway(services) into create_app. Each adapter must honor cancellation and bound its network calls. The gateway defaults to three seconds per adapter, fifteen seconds for processing and a separate three seconds for terminal event publication. A pending approval returns HTTP 202 with its reference. Implementations must bind approvals to the exact request and reauthorize before any future execution.

The default gateway projects terminal records into tenant-scoped notifications using the event manager. Configured PostgreSQL stores delivery state and Redis distributes live notifications across workers. Development can use bounded memory adapters. A custom injected gateway must wire its publication port to the event manager explicitly. Publication failure withholds the gateway response even when generation has already occurred.

Use /api/v1 for new frontend and integration work. See the [REST and WebSocket handoff](contracts/rest_v1.md) for supported methods, service ownership, access scopes, pagination, response formats and client contracts.

For the loopback-only, in-memory development container, run `docker compose -f backend/compose.dev.yaml up --build`. The image runs as a non-root user. Production requires separate service identity, PostgreSQL role provisioning and deployment configuration. The [Phase 1 report](../docs/agent_handoffs/PHASE_1_COMPLETION_REPORT.md) records build verification status.
