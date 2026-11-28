# Contributing

Work within the ownership boundaries in [AGENTS.md](AGENTS.md). Use Python 3.12, typed async ports, synthetic fixtures and explicit tenant context. Keep protected operations behind independent authorization. Submit backend changes on a feature branch with the tests and migration evidence relevant to the change.

Install the runtime lock and `backend/requirements-test.txt`, place PostgreSQL's `initdb` and `pg_ctl` on PATH, then run `python -m pytest -q backend/tests`. Validate the release contracts with `python -m backend.verification.release_contracts`. Include measured coverage and skipped checks in the review.

Coordinate any breaking contract proposal with Codex and affected producers and consumers before publishing a new version. Keep the v1.0.0 manifest and its source files intact. Human approval is required before merging the Phase 1 candidate.
