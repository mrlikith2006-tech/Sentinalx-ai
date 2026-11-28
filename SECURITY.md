# Security

Report suspected vulnerabilities privately to the repository maintainer using an established private channel. Include the affected revision, component, expected behavior and a synthetic local example. Omit credentials, raw prompts, personal information and confidential datasets.

Run defensive checks on authorized, isolated systems. Inject secrets at runtime. Use separate migration and application database roles and enforce organization scope from verified identity. Gateway access depends on an independent authorization decision. Risk scores are advisory. The development dashboard credential is for a single organization in local development.

Review the [trust model](docs/architecture/threat_model.md), [persistence deployment instructions](backend/contracts/persistence.md) and [candidate limitations](docs/agent_handoffs/PHASE_1_COMPLETION_REPORT.md) before deploying.
