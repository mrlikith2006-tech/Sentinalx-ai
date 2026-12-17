# Privacy compliance mapping (research-oriented)

This document maps selected requirements from the **Digital Personal Data
Protection Act 2023 (India) and DPDP Rules 2025**, the **GDPR**, the **NIST
Privacy Framework 1.0** and **ISO/IEC 27701** onto SentinelAI X Phase 4
controls. It distinguishes **implemented**, **partially implemented** and
**unsupported** items.

> **This is not a compliance determination.** It is an engineering gap map for
> research and planning. Legal applicability depends on role (data fiduciary/
> processor), jurisdiction, data categories and deployment facts that this
> repository cannot establish. No regulatory approval, certification or legal
> compliance is claimed anywhere in this project.

## Sources reviewed (2026-12-06)

- DPDP Act 2023 (Act 22 of 2023) and **DPDP Rules 2025**, notified
  13 Nov 2025 (G.S.R. 846(E)); phased commencement — Rules 1, 2, 17–21 immediate,
  Rule 4 after 1 year, Rules 3, 5–16, 22–23 after 18 months.
  Sources: MEITY notification text (dpdpa.in mirror), MEITY explanatory note,
  DSCI FAQ on retention/erasure.
- GDPR (Regulation (EU) 2016/679) — Articles 5, 17, 25, 30, 33, 35.
- NIST Privacy Framework 1.0 (Jan 2020) — Functions Identify-P, Govern-P,
  Control-P, Communicate-P, Protect-P.
- ISO/IEC 27701:2019 — PIMS extension of ISO/IEC 27001.

## DPDP Act 2023 / DPDP Rules 2025

| Requirement | Status | Evidence / gap |
|---|---|---|
| Notice to Data Principal before processing (s.5, Rule 3) | **Unsupported** | No notice-generation workflow exists; engine consumes already-collected data. |
| Consent withdrawal → erase personal data; erase when purpose no longer served (s.8(7), Rule 8) | **Partially implemented** | `request_deletion` + verified store deletion + `minimization_candidates` support erasure of governed records; no Data-Principal-facing request channel, no automatic purpose-liveness evaluation, and erasure covers metadata records only — payload stores are the RecordStore owner's responsibility. |
| 48-hour pre-erasure notice to individual (Rule 8) | **Partially implemented** | `pre_deletion_notice_hours` (default 48) skips premature deletions of active records; no actual notice delivery mechanism exists. |
- High-volume fiduciary 3-year retention schedule (Rule 8(1) r/w Third Schedule) | **Unsupported** | No class-of-fiduciary modeling; `RetentionPolicy` is per-class days only. SentinelAI X is not represented as such an intermediary. |
| Minimum 1-year retention of processing logs for sovereignty/security purposes (Rule 6(1)(e), 8(3)) | **Partially implemented** | `audit_retention_days` (365) exists in policy; audit store itself is Devin-owned and not wired here. |
| Data minimization (s.6) | **Implemented (control level)** | PII detection, redaction/anonymization, `minimization_candidates`, metadata-only reports/events. Minimization is enforced by policy ports, not proven end-to-end. |
| Security safeguards (s.8(4)) | **Partially implemented** | Zero Trust gateway, privacy engine, fail-closed outcomes exist upstream; full safeguard program is cross-agent and unevaluated. |
| Breach intimation to Board/Data Principals (s.8(6), Rules 7) | **Partially implemented** | `report_incident` records incident metadata; no Board/Data-Principal notification workflow or timeline enforcement. |
| Children’s data / verifiable parental consent (s.9) | **Unsupported** | No age/gardien modeling. |
| Significant Data Fiduciary duties (s.10) | **Unsupported** | No DPIA/DPO/audit-requirement modeling. |

## GDPR (where applicable — e.g., EU establishment or offering)

| Requirement | Status | Evidence / gap |
|---|---|---|
| Storage limitation (Art. 5(1)(e)) | **Partially implemented** | Retention periods + expiry sweep + deletion requests; no per-purpose duration justification records. |
| Right to erasure (Art. 17) | **Partially implemented** | Authorized, verified deletion path exists; exceptions/backups propagation and identity-proofing of requester are out of scope. |
| Data protection by design/default (Art. 25) | **Partially implemented** | Minimize-by-default detection/redaction, fail-closed UNKNOWN outcomes, metadata-only logging. |
| Records of processing (Art. 30) | **Partially implemented** | Inventory + purpose registry + governance reports are record-like, but lack controller/joint-controller fields and lawful-basis tracking. |
| Breach notification 72h (Art. 33) | **Unsupported** | Incident interface exists; no supervisory-authority workflow or deadline tracking. |
| DPIA (Art. 35) | **Unsupported** | No DPIA artifact workflow (research docs partially discuss risks). |
| International transfer rules (Chapter V) | **Unsupported** | `cross_border.default: deny` declared in policy; no transfer mechanism implementation. |

## NIST Privacy Framework 1.0

| Function | Status | Notes |
|---|---|---|
| Identify-P (inventory, risk assessment, data processing mapping) | **Partially implemented** | Inventory metadata, classification, detection signals; no systematic data-mapping of all processing activities. |
| Govern-P (governance structure, risk strategy) | **Partially implemented** | Versioned policies/configs with human-review gates; no enterprise privacy risk strategy artifact. |
| Control-P (policies, processes, monitoring) | **Implemented (component level)** | PII detection, redaction, retention, privacy engine with measurable synthetic evaluations. |
| Communicate-P (transparency, notices) | **Unsupported** | No notice/communication workflows. |
| Protect-P (incident response, remediation) | **Partially implemented** | Incident reporting interface + metadata events; no IR runbooks or remediation tracking. |

## ISO/IEC 27701 (PIMS)

| Theme | Status | Notes |
|---|---|---|
| PII lifecycle controls (11.7-ish: obtain, use, retain, erase) | **Partially implemented** | Obtain/use/retain/erase controls exist for governed metadata records; end-to-end PII inventory of *all* stores is absent. |
| Privacy by design | **Partially implemented** | See Art. 25 row. |
| Incident management | **Partially implemented** | Reporting interface only. |
| Audit & review | **Partially implemented** | Governance reports + bounded history; no periodic audit program evidence. |
| Certification | **Unsupported** | Certification requires accredited assessment; none exists or is claimed. |

## Cross-cutting honest limitations

- All evaluations are **synthetic fixtures**; no real-world precision/recall on
  production data is claimed (see PII_DETECTION.md, REDACTION.md).
- The privacy engine produces **evidence for policy**, never authorization;
  Zero Trust authorization remains Devin-owned and separate.
- Jurisdiction-specific duties (DPDP notice/consent, GDPR lawful basis,
  breach clocks) are mostly **unsupported** — this system is a control
  substrate, not a compliance product.
- Any certification, audit or legal sign-off requires independent qualified
  reviewers; nothing here should be represented otherwise.
