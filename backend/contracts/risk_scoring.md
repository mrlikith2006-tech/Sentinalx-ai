# Aggregate risk API and experimental baseline

**The initial weights, coverage floor, freshness window and classification thresholds are experimental defaults. They have not been scientifically validated.** Scores summarize service evidence for research and independent policy evaluation. They are not calibrated probabilities. LOW does not authorize an action. CRITICAL does not implement a policy denial.

## Inputs and reproducibility

The request context binds each assessment to the verified organization, agent, request and decision IDs. Each independent service supplies its own value, scale (unit or percent), confidence from zero to one, offset-aware observation time and availability. Omit absent assessments. Send only `{"available":false}` for a known outage. A provider reporting an error must not manufacture a zero score.

| Factor | Weight | Meaning of a higher input |
|---|---:|---|
| threat | 25 | More threat evidence |
| behavior | 15 | Greater anomaly |
| graph | 15 | Greater graph risk |
| privacy | 20 | Greater privacy risk |
| rag_integrity | 15 | Higher integrity, hence lower risk |
| agent_trust | 10 | Higher verified trust, hence lower risk |

Divide percent scores by 100. For integrity and trust use one minus the normalized input. A missing, unavailable, future-dated, zero-confidence or older-than-300-second signal has zero effective weight. For other observations the effective weight is the configured weight times confidence. Coverage is the sum of effective weights divided by the total configured weight. Below 65% coverage return UNKNOWN and a null score. Otherwise sum each normalized risk times its effective weight and divide by the total effective weight.

The inclusive lower bounds for MEDIUM, HIGH and CRITICAL are 0.30, 0.60 and 0.85. Smaller values are LOW. The baseline compares thresholds using rational arithmetic before serializing scores as floats. Replay by passing the saved signals, configuration and assessment time to score(). Factor contributions sum to the reported score within serialization precision. Conflicting signals can average out: inspect factor attribution before using the summary. Missing mandatory security checks are handled separately by the gateway.

## Interfaces and storage

POST /v1/risk-assessments accepts Signals from a trusted assessment publisher with independent risk.submit access. GET /v1/risk-assessments/{assessment_id} requires independent risk.read access to that resource in its organization. Both require bearer credentials. The default access adapter fails closed. Submitters cannot choose an organization, configuration, assessment timestamp or decision outcome. This endpoint is for service-produced evidence. A reporting client cannot supply the gateway's inference risk by posting a report.

Inject risk_collect to collect fresh evidence for a specific gateway context and inference request. The default mock collector returns missing signals. The gateway port records UNKNOWN then fails closed if a numeric assessment is required. Known results carry score, classification, history reference and configuration version to the independent authorization service.

Apply Alembic revision 0004 and grant the gateway SELECT/INSERT on aggregate_risk_records. History stores inputs, explanations, configuration and review reference under PostgreSQL row security. The local mock history retains the latest 256 assessments across the process. Reports contain identifiers and numeric evidence only.

## Reviewed updates

The initial configuration is version 1. A trusted deployment operator calls RiskEngine.activate(proposed, review_ref) with the next version and a reference to a completed human review. Inject a ReviewVerifier that authenticates the external review issuer and checks the human's authority and approval of the exact old and new configurations. Missing, denied, stale or concurrently superseded approval cannot activate a change. Runtime agents and REST clients have no configuration update interface.

Activation is per engine instance. The deployment owner must reapply reviewed configuration versions on startup and coordinate activation across workers. Each assessment captures the configuration actually used. This baseline performs no learning or automatic weight updates.
