# Data governance, retention and lifecycle

`privacy/data_retention.py` manages **inventory metadata**: classifications,
purpose registrations, retention deadlines, expiration tracking, authorized
deletion, exceptions, exports, incidents and governance reports. It stores no
payloads and never deletes user files or external records — deletion operates
on `DataRecord` metadata through an injected `RecordStore` port and is verified
by re-reading the store.

## Controls implemented

| Capability | Mechanism |
|---|---|
| Data inventory | `DataRecord`: ref, org, class, purpose, timestamps, state, access history — metadata only |
| Classification references | `Classification` literal aligned with privacy_policy.yaml classes |
| Purpose registration | `register_purpose` bound to verified identity; restricted records require a registered purpose |
| Retention periods | `RetentionPolicy.retention_days` per class (defaults mirror privacy_policy.yaml: internal 90d, confidential 30d, restricted/unknown 7d); versioned via `activate_policy` + human review |
| Expiration tracking | `expires_at` computed at registration; `sweep()` marks `expired` — never deletes |
| Authorized deletion | `DeletionRequest` → per-record `privacy.records.delete` grant → store delete → read-back verification; 48h pre-deletion notice window skips active records inside it |
| Data minimization | `minimization_candidates()` review queue (expired/over-retained); recommendations only |
| Access history | `record_access` appends `AccessRecord` metadata behind `privacy.records.read` |
| Lifecycle | states: active → expired → deletion_requested/deleted/exported |
| Export | `export_inventory` → `ExportManifest`, metadata only, behind `privacy.inventory.export` |
| Deletion verification | post-delete `store.get` must return None else `verification_failed` |
| Exceptions | `request_exception` requires independent `ExceptionApprover` approval + review_ref; applies new expiry |
| Incidents | `report_incident` metadata-only interface (kind/severity/refs), org-scoped |
| Governance reports | `governance_report` counts by class/state, pending reviews, exceptions, deletions, incidents |
| Events | `Event` producer `privacy`, kinds PRIVACY_ASSESSED/PRIVACY_BLOCKED, metadata payloads only |
| Org isolation | every operation keyed by `identity.organization_id`; cross-org refs are non-disclosing `not_found`/denied |

## Failure posture

Unknown credentials, identity mismatch, scope violations and missing approvers
raise or deny — nothing defaults to allow. Event-publication failures never
alter governance outcomes. `InMemoryRecordStore` is non-durable and for
tests/evaluation only; production needs an approved durable store.

## Tests

`tests/test_data_retention.py` — 19 synthetic lifecycle scenarios: expiry
computation, sweep-without-delete, authorized/denied/verified deletion,
notice-window skip, exception approval gating, org isolation, exports,
incidents, reports and policy versioning.

## Limitations

- This is a metadata/governance layer. It does not store, encrypt, backup or
  physically erase payloads — the RecordStore owner must implement real
  erasure and prove it.
- Retention periods are configuration, not legal determinations; deployments
  must map them to applicable law per data category and jurisdiction.
- Legal-hold semantics are approximated by exceptions; no court-order workflow.
- Backup/replica deletion propagation is out of scope.
- See COMPLIANCE_MAPPING.md for the requirements-level view.
