# SentinelAI X

SentinelAI X coordinates defensive AI assessments, independent authorization and provider execution. The proposed Phase 1 release is **v0.1.0**, with shared contracts **v1.0.0**. The backend is available for review. Outstanding acceptance gates are listed in the [completion report](docs/agent_handoffs/PHASE_1_COMPLETION_REPORT.md).

## Run the gateway locally

From the repository root, activate a Python 3.12 virtual environment and run:

```sh
python -m pip install --require-hashes -r backend/requirements.lock
python -m uvicorn backend.main:app --host 127.0.0.1 --no-access-log --timeout-graceful-shutdown 10
```

Open `http://127.0.0.1:8000/docs` for the interactive API or `/api/v1/health/ready` for readiness. The default configuration supports a local startup without credentials. Protected operations require configured identity and authorization services. The application reads process environment variables listed in [.env.example](.env.example).

See the [backend guide](backend/README.md) for development tests and PostgreSQL setup, the [architecture](docs/architecture/system_design.md) for trust boundaries, the [API guide](docs/api/README.md) for client contracts and [AGENTS.md](AGENTS.md) for ownership.
