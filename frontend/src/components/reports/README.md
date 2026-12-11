# Reports and export center

Organization previews use published read operations for Gateway events,
agent metadata, policy versions, stored risk, audit reference counts,
and Gateway readiness. Each read is authorized by the Gateway. The
active organization comes from the verified session. Date-filtered
previews load up to 100 records and apply the upper bound locally.
The interface labels this coverage and excludes mock responses.

Research previews use selected aggregate artifacts already displayed in
the Research Laboratory, Digital Twin, Explainable AI, and RAG Security.
They retain recorded conditions and limitations. MCP review receipts
cannot populate an operational report. Archive entries do not acquire
an organization or date range from the user's active session.

CSV and JSON export the preview's allowlisted fields. CSV cells that
could be interpreted as formulas are escaped. Chart SVGs use escaped
text and include units, conditions, source and study scope. Printable
layouts support the browser's Save as PDF feature. No PNG exporter or
server-generated file type is available. The audit summary exports
only its aggregate count and never exports raw audit history.

`POST /api/v1/reports` requires `reports.submit` and accepts only
`experiment_ref` and `evidence_ref` UUIDs. It returns an acceptance
receipt and can respond 501 until the service is connected. Gateway
status, stored report history, and authorized file download lack
published routes. The local page history records receipts, export
preparation, and print dialog actions without claiming file delivery.
