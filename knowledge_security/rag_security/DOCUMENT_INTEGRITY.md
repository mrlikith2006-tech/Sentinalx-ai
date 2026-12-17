# Document integrity and validation

The implementation is owner-local and uses the frozen backend Identity and Check
types. It adds no public routes or canonical event kinds. DocumentIntegrityService
is an in-memory development service, with independently injected identity,
authorization, human verification, and event publication ports. Every operation is
authorized. Organization scope comes from the identity service; arbitrary identity
or human-status claims are never accepted in registration metadata. The human
verification adapter must authenticate an actual human; it must not simply echo a
caller-provided role. Separate registration and review principals are required.

## Lifecycle and use

Register a Registration with a source reference, document reference, opaque
provenance reference, filename, expiry, and optionally an independently obtained
expected SHA-256. Supply bytes directly; no URLs or filesystem paths are opened.
Registration records the raw digest, UTC time, actor and monotonically increasing
version. Subsequent registrations create new versions and require fresh validation
and review. Duplicate detection compares raw SHA-256 within the verified tenant.
Duplicates are reported, not silently merged or granted approval.

`validate` transitions REGISTERED or QUARANTINED to PENDING_VALIDATION, parses the
matching registered bytes, and records a ValidationReport. Invalid content or a
digest mismatch quarantines the document. Successful parsing remains pending human
review. `review` requires the reviewed version and raw SHA-256 and rejects a stale
review before moving that version to VERIFIED or REJECTED. `restrict` quarantines
or revokes a nonterminal version and clears its approval. A quarantined version can
be revalidated; rejected, revoked and expired versions cannot be validated again.
Corrected documents require new registration. `history` returns version snapshots;
these are historical evidence, never authorization to use an old version. `assess`
checks only the current verified version and quarantines any changed bytes.

Expiration is evaluated on validation, approval, history access and integrity
assessment. Expired content cannot clear assessment, even if expiry publication
fails. No background expiry scheduler or deletion workflow is deployed. Consumers
must check the returned state is VERIFIED; a report with valid=true alone is not
approval. This service does not wire the gateway or mutate its SourceRegistry.

## Parsing and limits

TXT and Markdown are UTF-8 text; Markdown is not rendered. JSON requires an object
or array, rejects duplicate keys and nonfinite constants, and normalizes key order.
CSV uses the standard library CSV parser with consistent column counts; formula
strings remain inert text and require separate protection if exported to a spreadsheet.
HTML uses BeautifulSoup's standard-library parser; active elements are removed and
only text is returned. It never opens links or loads resources. HTML parsing is
tolerant, not strict HTML conformance validation. TXT/Markdown have no definitive
magic signature, so validation establishes UTF-8 text compatibility, not unique type.

PDF uses pypdf, rejects encryption and limits pages. Scripts, actions, attachments,
fonts and links are never executed, rendered or fetched. Image-only PDFs with no
extractable text are rejected; OCR is not implemented. DOCX uses zipfile and
defusedxml, validates the document part and content type, rejects macros, embedded
objects, DTDs/entities and external relationships. Archive entries are read in
memory and never extracted onto disk. Paragraph text is supported; layout, drawing
text, headers, comments and tracked-change semantics are not certified. Neither
PDF nor DOCX is a malware scanner or complete format-conformance validator.

Default limits: 2 MB input, 200,000 normalized characters, 50 PDF pages, 100 ZIP
entries, 8 MB expanded archive bytes, five-second worker deadline, 256 MB worker RSS.
Each parse runs in a spawned process; the parent polls every 10 ms, terminates on
timeout or observed memory overflow, and joins/kills workers on all exit paths.
RSS is sampled, not a hard allocation limit: transient allocation overshoot is
possible. Deployment must add OS memory/CPU/process/network/filesystem isolation
and admission control. The worker is process isolation, not a hardened sandbox.
Service methods serialize metadata mutations with an asyncio lock. Parser calls
run off the event loop; cancellation can leave a bounded worker completing and a
safe pending-validation record. Multi-process concurrency and durable recovery are
not supported. Do not expose the standalone parser without request admission limits.

## Integrity, provenance and trust assumptions

Raw SHA-256 checks byte consistency; normalized SHA-256 fingerprints NFC UTF-8 text
with LF newlines (`nfc-lf-v1`). Raw and normalized hashes have distinct meanings;
normalization can deliberately equate byte-distinct documents. Neither hash proves
truth, authorship, authenticity or freedom from malicious claims. Provenance refs
are references to owner-controlled evidence, not cryptographic attestations.
Human review records accountability, not a factual truth guarantee or access grant.

Reports include format, bytes, characters, paragraph/page/row units, digests and
normalization version. No author name, document body, filename or parser exception
is emitted in integrity events. Normalized content is returned separately by the
parser and is not retained by the metadata service. Privacy evaluation is still
mandatory before storing or disclosing content in a downstream system.

Internal IntegrityEvent publication precedes each committed transition and contains
only opaque references, state, version, timestamp and stable code. Sink failure
prevents commit. This is not a transactional durable outbox: a sink may accept an
event before a crash or timeout prevents local commit, and a caller retry can create
another event. Production requires durable transactions, replay keys and reconciliation.
No remote publication bridge, retention scheduler or final integration is supplied.

## Dependencies and evidence

`knowledge_security/requirements-documents.txt` records installed parser versions.
pypdf 7.2.0 (BSD-3-Clause) and defusedxml 0.7.1 (PSF license) were installed for this
work. Existing BeautifulSoup and psutil are pinned in the profile. Dependencies were
checked against project metadata, not independently audited for vulnerabilities:
[pypdf](https://pypi.org/project/pypdf/) and
[defusedxml](https://pypi.org/project/defusedxml/).
The active interpreter is Python 3.11.9; Python 3.12 deployment remains unverified.
Synthetic tests use reportlab to generate harmless PDF text; it is a test-only
dependency. Run `python -m pytest knowledge_security/tests -q`.
