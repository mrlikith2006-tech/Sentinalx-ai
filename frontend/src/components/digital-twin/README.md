# Digital Twin frontend

The dashboard uses Cline's service schemas in `digital_twin/api/schemas.py`
and the Phase 5 OpenCode handoff. The Gateway's `POST /api/v1/digital-twin`
requires `digital-twin.submit` and returns a submission receipt only.
Discovery of a simulation ID or a claim of progress from that receipt is
unsupported.

## Verified integration

`TWIN_VERIFIED_PROXY_ENABLED` defaults to false. Set it in the frontend
build environment only after the integration owner verifies the same-origin
`/twin/v1` proxy, server-side cookie-to-service authentication, request
forgery protection, organization isolation, and independent operation
authorization. The current development bearer stub and pass-through action
dependency do not provide those guarantees. The frontend never requests,
creates, stores, or sends development bearer tokens.

The configured frontend consumes the catalog, simulation list/detail/create,
start/pause/resume/cancel, paginated events, results, history, resource
report, policy comparison, and dataset generation. It validates responses,
does not automatically retry writes, and scopes the cache to organization
and verified session. The policy interface sends one fixed, fictional
document-read case and cannot modify an active policy.

## Producer limitations

- Twin REST reports `pending`, `running`, `paused`, `completed`, `failed`,
  and `cancelled`. Pending is the single creation state. Initializing and
  ready are not separately published.
- Progress uses returned state, clock, count, and paginated events. The service
  does not publish a percent complete or a WebSocket feed. Pause/resume set
  flags without checkpointing the job.
- Normal operations are the executable REST catalog. Authorization, privacy,
  and reliability appear as research categories. The frontend does not submit
  arbitrary scenarios or override Cline's scenario seed, duration, or workload.
  The current engine path does not apply changes from the config endpoint.
- The scenario execution branch returns data to the job manager without
  copying all result, event, and state updates into the simulation record.
  History records may lag the execution state. Empty reports remain empty
  and are unavailable for export. Resource values are shown as reported.
- Dataset generation returns metadata only. Agent registration does not expose
  an agent list in `SimulationView`. The offline graph and inventories come
  from the published generator sample and are not joined to active runs.

## Artifact provenance

Run `python -m frontend.scripts.project-digital-twin-artifacts` from the
repository root with Cline's dependencies installed. The script generates
a bounded fictional enterprise, projects only organization/department/agent/
resource metadata, imports the approved scenario descriptions, and copies
Cline's committed research results with the original mock/component labels.
The full generated dataset hash identifies inputs for reproduction. The
displayed graph is a projection and its serialized bytes have a different
hash. Offline configuration export creates a draft request only.
