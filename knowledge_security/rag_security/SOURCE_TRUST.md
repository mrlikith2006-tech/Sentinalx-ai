# Knowledge source trust baseline

`source_trust.py` contains an owner-local SourceTrustService and a pure
`assess_source` scorer. The existing SourceRegistry remains the gateway's trusted,
operator-provisioned development catalog. No automatic trust-to-approval conversion,
network endpoint or cross-service composition has been added.

## Evidence and scoring

Initial weights, thresholds, evidence lifetime, freshness decay and adjustment cap
are experimental assumptions, not calibrated probabilities or empirical findings.
Weights are provenance 20, verification 20, document integrity 25, freshness 10,
human-reviewed reliability 15 and consistency 10. Each evidence observation has an
opaque reference, value, confidence and offset-aware timestamp. Only an independently
authorized evidence publisher may register metadata. Provenance measures evidence
quality supplied by that publisher; an opaque provenance reference alone proves
nothing. Document integrity remains a separate mandatory validation operation.

Missing, future, older-than-300-second or zero-confidence observations receive zero
effective weight. Human review remains valid only until its explicit expiry and only
for its bound source version. Freshness declines linearly from one at the declared
content-update time to zero after 30 days; a future date is excluded. Freshness dates
must come from the authorized publisher, not untrusted document text. No website,
certificate, publisher name, domain suffix or authoritative-looking title receives
an automatic reliability bonus.

Effective weight equals configured weight times confidence. Coverage is effective
weight divided by total configured weight. Below 0.60 coverage, the score is null
and classification UNKNOWN. Otherwise the baseline is the effective-weighted mean.
Arithmetic uses rational values for aggregation and threshold comparisons. Coverage
is reported as confidence: it measures evidence availability, not probability of truth.
Factor contributions sum to the baseline; the separately reported adjustment is the
actual clamped change, so contributions plus adjustment equal the final score.

Classification thresholds are LIMITED >=0.50, TRUSTED >=0.75 and VERIFIED >=0.90.
Lower scored results are UNVERIFIED. VERIFIED additionally requires current successful
verification evidence and human-reviewed reliability. Suspended/revoked sources or
current explicit zero-valued integrity/verification evidence are RESTRICTED with a
null score. These restrictions take precedence over adjustments. VERIFIED denotes
the baseline's evidence conditions, not factual verification of source claims.

## Identity, history and human controls

Identity and action authorization are independent injected typed ports using the
backend's Identity and Check contracts. Tenant IDs are derived exclusively from
verified identity. Metadata captures source/publisher/provenance/revision references,
display label, verification status, observations and content-update time. New source
revisions append immutable snapshots and clear old adjustments. A publisher identity
change clears verification and creates a zero consistency observation. Reusing the
current revision reference is rejected. Other consistency observations are supplied
by authorized upstream assessors; this module does not claim semantic contradiction
detection or independently authenticate publishers.

Human adjustments bind the exact previous snapshot, reliability value, delta, expiry
and review reference through `review_digest`. The review port must verify an actual
authorized human's approval of that digest, not simply identify the caller. The
reviewer must differ from the registering principal and match the authenticated
adjustment actor. Deltas are bounded to +/-0.20. Expired/stale/replayed reviews are
rejected or excluded. Changes increment the source version and preserve history.
Suspension and revocation prevent further registration/adjustment; no automatic
reactivation exists. Restricted sources never obtain a score through adjustments.

Configuration versions are sequential and tenant-scoped. Activation requires the
same independent human verification bound to both old and proposed configurations
and organization. Every assessment captures the source snapshot, complete config,
timestamp, attribution and adjustment. Source, assessment and config histories are
available only through authorized reads. The pure scoring function assumes validated
owner-provided snapshots; callers must not bypass service authorization in deployment.

## Central risk compatibility

`TrustAssessment.observation()` returns the central engine's Observation type: a unit
score, confidence and aware timestamp, or explicit unavailable for unknown/restricted
scores. The existing Signals schema has no source_trust field. This implementation
does not map source reputation into agent_trust or relabel it as document integrity.
Adding that factor requires Codex and affected owners' contract approval.

`integrity_signals()` produces the existing Signals type containing only the actual
fresh document-integrity observation, retaining its original observation time and
confidence. Stale/missing evidence and suspended/revoked sources export unavailable.
The central engine still applies its own coverage and freshness rules. A lone
rag_integrity observation does not meet its aggregate coverage floor. Neither adapter
grants access, approves documents or establishes factual truth.

## Events and deployment limits

The publisher receives existing v1 risk.updated notifications from producer rag,
with verified organization, request correlation and opaque assessment references.
Source/configuration changes get a stored TrustChangeObservation whose assessment
reference is the event subject; assessed trust results use their own assessment ID.
Authorized `changes()` reads resolve change observations within their organization. No
display labels, document content or free-form reason strings are published. Publication
must acknowledge before a source/config/history mutation is committed. Calls have
bounded deadlines, default three seconds, with no automatic retries. Missing or
failed identity, authorization, review or publication services fail safely.

State and histories are in memory under a per-instance asyncio lock. This is not a
durable registry, distributed lock or transactional outbox. A crash/timeout after a
sink accepted an event may leave an unmatched notification. Deployment needs durable
history/outbox/replay handling, bounded storage/admission control, external review
verification, secret provisioning and service adapters. No such integration is claimed.

## Synthetic evaluation findings

The actual eight-case evaluation is saved in
`knowledge_security/research/results/source_trust_synthetic_v1.json`, including full
synthetic snapshots, configuration and factor attribution. Assessment time is fixed
at 2026-12-06 00:00 UTC; UUIDs identify synthetic fixtures. Generated assessment UUIDs
vary across runs; numeric scoring and classification are deterministic.

- Complete, reviewed evidence: VERIFIED, score 1.00, confidence 1.00.
- Complete positive metadata without human reliability review: TRUSTED, score 1.00,
  confidence 0.85. This demonstrates the distinction between score and evidence coverage.
- Lower-quality synthetic evidence: LIMITED, score 0.58, confidence 1.00.
- Poor synthetic evidence: UNVERIFIED, score 0.37, confidence 1.00.
- Authoritative name alone: UNKNOWN, null score, confidence 0.00.
- Explicit integrity failure: RESTRICTED, null score, confidence 1.00.
- Revoked source: RESTRICTED, null score, confidence 1.00.
- Stale observations: UNKNOWN, null score, confidence 0.25.

These are deterministic functional examples, not statistical validation, benchmarks,
real-source judgments or evidence that the weights improve security. No external
documents were collected. Reproduce the cases using `evaluation_cases()` and `NOW`
from `knowledge_security/tests/test_source_trust.py`, call `assess_source` with
`TrustConfig()`, and serialize each result with `model_dump(mode="json")`.

Tests cover all classifications, name invariance, confidence/freshness boundaries,
factor arithmetic, invalid configs, central risk compatibility, review binding,
tenant isolation, publication failure, source revisions, suspension and revocation.
Run `python -m pytest knowledge_security/tests -q`. Python 3.12 deployment remains
unverified; local verification uses Python 3.11.9.
