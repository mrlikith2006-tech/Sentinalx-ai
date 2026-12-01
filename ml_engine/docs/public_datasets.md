# Public dataset availability and licensing

This page reports the **actual** state of the Phase 3 dataset registry. It is a
metadata registry, not a download mechanism. No external benchmark file is
bundled in this repository, and the pipeline does not fetch remote data.

## Registered entries

Registry versions below are local metadata placeholders. They are not verified
upstream releases, commits or record counts.

| Key | Dataset | Availability | Approval | Declared licence | Licence review | Permitted purposes | Content flags |
|---|---|---|---|---|---|---|---|
| `synthetic-security-events` | SentinelAI X synthetic security events | Generated in code | Approved | `LicenseRef-SentinelAI-Synthetic-1.0` | Reviewed locally | All purposes | No sensitive or adversarial content |
| `jailbreakbench-behaviors` | JailbreakBench JBB-Behaviors | External download required | Metadata only | MIT (declared) | Declared, unverified | Evaluation, research | Adversarial content |
| `xstest` | XSTest exaggerated-safety test set | External download required | Metadata only | CC-BY-4.0 (declared) | Declared, unverified | Evaluation, research | Adversarial content |
| `toxicchat` | ToxicChat | External metadata only | Prohibited | CC-BY-NC-4.0 | Not reviewed | None | Real conversations; sensitive and adversarial content |

`synthetic-security-events` is the only entry with `approval_status=approved`.
The two benchmark entries are `metadata_only`: `require_usable()` rejects them
for training even though their declared licences are on the default allowlist.
ToxicChat is `prohibited` and must not be downloaded, ingested, logged or used
for training.

## Availability

- **Synthetic:** 72 abstract records are generated deterministically from
  in-repository templates. There is no external file, network call or
  third-party content. This is the only dataset used for actual pipeline runs.
- **JailbreakBench JBB-Behaviors:** not present. The entry points at the public
  project URL and records that a manual download would be required.
- **XSTest:** not present. The entry points at the public project URL and
  records that a manual download would be required.
- **ToxicChat:** not present and explicitly prohibited. It is registered only
  to document the rejection decision.

No record counts, checksums or train/test statistics are reported for the
external entries because none were acquired or evaluated.

## Licensing restrictions and caveats

- The MIT and CC-BY-4.0 identifiers are **upstream declarations copied into the
  registry**, not independently verified legal conclusions. An attempted web
  verification during Phase 3 failed with an HTTP 402 response, so the
  declarations, upstream versions and terms were not re-checked.
- MIT and CC-BY-4.0 are attribution licences. Any future use must preserve the
  required notices and comply with the upstream terms. CC-BY-4.0 does not add
  share-alike terms, but attribution remains mandatory.
- CC-BY-NC-4.0 does not permit commercial use. ToxicChat is prohibited for
  additional reasons: it contains real user-assistant conversations and is
  outside the repository's synthetic/public-metadata boundary.
- The default `LicensePolicy` blocks unlisted licences, commercial use without
  permission, and redistribution without permission. It records attribution,
  share-alike and missing-licence-URI obligations.
- A permissive licence does not by itself make a dataset safe or approved.
  Approval also depends on content sensitivity, purpose, privacy review,
  defensive content controls and the registry's `approval_status`.
- No legal review, data-processing agreement or privacy impact assessment has
  been completed for any external benchmark. Do not describe the registry as
  legal clearance.

## Approval checklist for future ingestion

Before an external dataset can move from `metadata_only` to `approved`:

1. Obtain the file through a controlled, authorized process; never add it to
   this repository by default.
2. Pin and verify the upstream version, licence text, record count and
   checksum; retain the evidence.
3. Complete legal and privacy review for the intended purpose, including
   commercial use and redistribution.
4. Confirm the content boundary. Real conversations, credentials, personal
   data, confidential records and actionable attack payloads require an
   explicit approved handling decision.
5. Apply defensive content controls and minimization. Do not log, bundle or
   expose raw adversarial prompts.
6. Update the registry entry's licence review, approval status, allowed
   purposes and content flags.
7. Record provenance and a content hash in the pipeline manifest; export text
   only when the licence permits redistribution.

## Limitations

- The external entries are pointers, not evidence of availability.
- Upstream licence declarations are unverified and may change.
- The registry does not provide legal advice or replace organizational review.
- No external benchmark performance, coverage or representativeness claim is
  made.
- The synthetic dataset is balanced by construction and is not a substitute for
  real-world evaluation data.
