# Gateway foundation

Run from the repository root using Python 3.12.

```sh
python -m pip install -r backend/requirements.txt
python -m uvicorn backend.main:app --host 127.0.0.1 --no-access-log --timeout-graceful-shutdown 10
```

Open /docs for interactive OpenAPI documentation. /health and /health/live report process health. /health/ready reports whether the gateway foundation has initialized. The default inference adapter rejects authenticated requests with 503 until a verifier is connected. The factory accepts a typed Gateway implementation for injection.

Environment settings are read at app creation. SENTINEL_ENVIRONMENT accepts development (default), testing or production. SENTINEL_REQUESTS_PER_MINUTE controls the shared fixed-window limit per worker for /v1 HTTP traffic (default 60). Configure a shared limiter for multiworker deployment.

For an isolated single-tenant dashboard demo, set SENTINEL_DASHBOARD_TOKEN to a runtime secret of at least 16 characters and connect to /v1/events with a Bearer Authorization header using a compatible WebSocket client. Production disables the mock subscription. The stream sends a connected frame and best-effort decision identifiers from this worker. Durable replay, browser session authentication and tenant filtering require integration with the identity and event services.

Install backend/requirements-test.txt and run `python -m pytest backend/tests`. Tests use synthetic credentials and application-local state. Build the container from the repository root with `docker build -f backend/Dockerfile .`.

See [Persistence contract](contracts/persistence.md) for migration, database role, synthetic seed, health cache, retention and isolated integration-test instructions. Production readiness now requires PostgreSQL at the expected migration revision.
