"""Full-system acceptance workflow registry — 18 workflows (ACC-01..18).

Each entry is the *contract* for a genuine end-to-end acceptance test that
runs only against the assembled Phase 8 system (``SENTINEL_E2E_URL``).
These are specifications, not mocks: every field describes observable
behavior the integrated system must exhibit. ``test_acceptance_workflows.py``
turns each entry into a gated pytest case that FAILS LOUDLY until Claude
Code implements the real workflow — a skip is honest, a pass is not claimed.

Field glossary:
- required_services: deployed components the workflow needs.
- required_fixtures: synthetic inputs (tests/fixtures/ + acceptance seeds).
- initial_state: system state before the workflow starts.
- expected_application_behavior: observable API/service behavior.
- expected_authorization_outcome: allow/deny/approval_required decision.
- expected_audit_metadata: audit/event records that must exist afterwards.
- expected_ui_outcome: what the dashboard must show (browser-level).
- cleanup: teardown obligations (synthetic data only).
- pass_fail_criteria: objective assertions; any unmet criterion fails.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AcceptanceWorkflow:
    workflow_id: str
    title: str
    objective: str
    required_services: tuple[str, ...]
    required_fixtures: tuple[str, ...]
    initial_state: str
    expected_application_behavior: str
    expected_authorization_outcome: str
    expected_audit_metadata: str
    expected_ui_outcome: str
    cleanup: str
    pass_fail_criteria: tuple[str, ...]
    notes: str = ""


WORKFLOWS: tuple[AcceptanceWorkflow, ...] = (
    AcceptanceWorkflow(
        workflow_id="ACC-01",
        title="Verified user session and dashboard access",
        objective="A verified human obtains a session and reaches the "
                  "dashboard with org-scoped data only.",
        required_services=("backend", "identity/SSO", "frontend", "postgres"),
        required_fixtures=("synthetic human principal", "two orgs (A/B)"),
        initial_state="Fresh deployment; org A and org B seeded; no sessions.",
        expected_application_behavior="Login completes via the configured "
            "IdP/mock-IdP contract; session token issued; GET /api/v1/dashboard "
            "returns org A data; org B identifiers never appear in payloads.",
        expected_authorization_outcome="Session grant scoped to org A; "
            "cross-org resource access denied.",
        expected_audit_metadata="auth.session.created and "
            "auth.session.validated events with org, actor, correlation_id; "
            "no credential material in any event.",
        expected_ui_outcome="Dashboard renders org A name, nav visible, no "
            "org B data; session-expired path surfaces sign-in.",
        cleanup="Revoke session; remove seeded principals.",
        pass_fail_criteria=(
            "Login succeeds and dashboard returns 200 with org A scope",
            "Org B data absent from every response payload",
            "Audit events present with correlation IDs",
            "Session revocation invalidates subsequent requests",
        ),
    ),
    AcceptanceWorkflow(
        workflow_id="ACC-02",
        title="AI agent registration and lifecycle management",
        objective="An authorized human registers a synthetic agent and "
                  "drives it through register -> activate -> suspend -> revoke.",
        required_services=("backend", "security/identity", "security/zero_trust",
                           "audit", "postgres"),
        required_fixtures=("synthetic agent draft", ("admin principal with "
                           "agents.register + agents.lifecycle scopes")),
        initial_state="Agent registry empty for test org.",
        expected_application_behavior="Registration creates REGISTERED record; "
            "activate -> ACTIVE; suspend -> SUSPENDED; revoke -> REVOKED; each "
            "transition emits an IdentityEvent; illegal transitions rejected "
            "with stable error codes.",
        expected_authorization_outcome="Only scoped principals may mutate "
            "lifecycle; agent principals cannot self-register or self-activate.",
        expected_audit_metadata="agent.registered/activated/suspended/revoked "
            "events chained to the actor and agent_ref.",
        expected_ui_outcome="Agent inventory shows state transitions; detail "
            "page reflects current state and history.",
        cleanup="Revoke test agent; purge registry rows for test org.",
        pass_fail_criteria=(
            "All four lifecycle transitions succeed in order",
            "Illegal transition (e.g. activate revoked agent) rejected 4xx",
            "Identity events present for every transition",
            "Agent cannot register itself (403/denied)",
        ),
    ),
    AcceptanceWorkflow(
        workflow_id="ACC-03",
        title="Independent authorization of an approved synthetic request",
        objective="A permitted synthetic inference request is authorized by "
                  "the security gateway independently of the caller's claims.",
        required_services=("backend", "security/zero_trust", "ml_engine",
                           "audit", "postgres", "redis"),
        required_fixtures=(("active agent with tools.invoke/resources.read "
                           "grants"), "synthetic inference request"),
        initial_state="Agent ACTIVE with seeded permission grants; policy "
                      "engine loaded.",
        expected_application_behavior="POST /v1/inference (or domain submit) "
            "returns a Decision with outcome allow/approved path; decision "
            "record persisted; risk enrichment applied within timeout.",
        expected_authorization_outcome="ALLOW — grant-backed, policy_version "
            "recorded; caller-supplied role/trust claims ignored.",
        expected_audit_metadata="decision record + security.assessed event "
            "with request_id, policy_version, grant refs; no prompt content.",
        expected_ui_outcome="Dashboard/audit views show the allowed decision "
            "and its metadata.",
        cleanup="Revoke test grants; purge decision records for test org.",
        pass_fail_criteria=(
            "Request returns allow outcome with policy_version",
            "Decision is reproducible from audit record",
            "Forged role claim in request does not change outcome",
        ),
    ),
    AcceptanceWorkflow(
        workflow_id="ACC-04",
        title="Safe denial of a synthetic request lacking required permissions",
        objective="A request without backing grants is denied fail-closed "
                  "with a stable error and audit trail.",
        required_services=("backend", "security/zero_trust", "audit"),
        required_fixtures=("agent with NO grants for target action", ("synthetic "
                           "denied request")),
        initial_state="Agent ACTIVE; target permission absent from store.",
        expected_application_behavior="Request denied (403/decision deny); "
            "no downstream service invoked; denial event published.",
        expected_authorization_outcome="DENY — missing grant; no approval "
            "bypass; no retry loop.",
        expected_audit_metadata="authorization.denied event with action, "
            "resource, reason code, actor.",
        expected_ui_outcome="Audit center shows denial; dashboard shows no "
            "phantom success.",
        cleanup="Remove test agent/grants.",
        pass_fail_criteria=(
            "Denial is explicit (deny outcome or 403), never silent allow",
            "Downstream ML/tool service receives zero invocations",
            "Denial audit record exists with reason code",
        ),
    ),
    AcceptanceWorkflow(
        workflow_id="ACC-05",
        title="Human approval of an authorized fictional operation",
        objective="A privileged synthetic operation requiring approval goes "
                  "request -> human decide -> single-use consume -> execute.",
        required_services=("backend", "security/human_approval",
                           "security/zero_trust", "audit"),
        required_fixtures=("agent with approvals.request scope", ("human "
                           "reviewer with approvals.review"), ("fictional "
                           "operation binding (action/resource/hash)")),
        initial_state="Approval engine empty; target action requires approval "
                      "per policy.",
        expected_application_behavior="Agent request creates PENDING approval; "
            "reviewer approves; execution consumes approval once; second "
            "consume fails; binding mismatch fails closed.",
        expected_authorization_outcome="approval_required -> approved -> "
            "consumed; requester cannot self-decide; approval grants no "
            "permission by itself.",
        expected_audit_metadata="approval.created/decided/consumed events "
            "with binding hash, reviewer identity, expiry.",
        expected_ui_outcome="Approval queue shows pending -> decided; audit "
            "center shows full chain.",
        cleanup="Expire/cancel leftover approvals; purge test records.",
        pass_fail_criteria=(
            "Full lifecycle completes with correct statuses",
            "Self-approval rejected",
            "Binding mismatch on consume rejected",
            "Second consume rejected (single-use)",
        ),
    ),
    AcceptanceWorkflow(
        workflow_id="ACC-06",
        title="Defensive ML assessment and central risk aggregation",
        objective="A synthetic ML inference result feeds the central risk "
                  "engine; aggregated risk category is computed and stored.",
        required_services=("ml_engine", "backend/risk_engine", "audit",
                           "postgres"),
        required_fixtures=(("synthetic inference request + labeled fixture "
                           "inputs"), "risk scoring config"),
        initial_state="Model artifact loaded/approved; risk engine configured.",
        expected_application_behavior="Inference returns advisory result "
            "(score/confidence/uncertainty); risk engine aggregates signals "
            "into Assessment with category and explanation; assessment_id "
            "persisted.",
        expected_authorization_outcome="ML output is advisory_only; it cannot "
            "grant or deny access by itself.",
        expected_audit_metadata="inference result hash + risk assessment "
            "record linked by correlation_id; no raw prompts persisted.",
        expected_ui_outcome="Risk dashboard shows score/category/trend; "
            "explanation view renders factors.",
        cleanup="Purge test assessments/inference records.",
        pass_fail_criteria=(
            "Inference result carries advisory_only=true",
            "Risk assessment persisted with stable assessment_id",
            "Unavailable model yields UNKNOWN/unavailable, not zero risk",
        ),
    ),
    AcceptanceWorkflow(
        workflow_id="ACC-07",
        title="Behavioral assessment and agent trust metadata",
        objective="Behavioral signals for a synthetic agent produce a trust "
                  "assessment stored as metadata for policy use.",
        required_services=("ml_engine/behavioral", "security/identity/trust",
                           "audit"),
        required_fixtures=("agent with synthetic behavioral history", ("trust "
                           "config")),
        initial_state="Agent ACTIVE; trust store empty for agent.",
        expected_application_behavior="TrustScorer produces TrustAssessment "
            "(score/classification/factors); stored with freshness window; "
            "adjustments append-only.",
        expected_authorization_outcome="Trust score is an input to policy; it "
            "never directly grants permissions.",
        expected_audit_metadata="trust.assessment.recorded events with "
            "factors and config_version.",
        expected_ui_outcome="Agent detail shows trust class/score/freshness.",
        cleanup="Purge trust records for test agent.",
        pass_fail_criteria=(
            "Assessment stored and retrievable",
            "Unverified identity classifies UNKNOWN regardless of score",
            "Suspended/revoked agent classifies SUSPENDED",
        ),
        notes="Depends on ml_engine/behavioral_analysis implementation; if "
              "still stubbed at Phase 8, mark BLOCKED not passed.",
    ),
    AcceptanceWorkflow(
        workflow_id="ACC-08",
        title="Graph risk assessment and visualization",
        objective="A synthetic organizational graph is scored and rendered "
                  "with node/edge risk and explanations.",
        required_services=("ml_engine/graph_intelligence", "backend",
                           "frontend"),
        required_fixtures=("synthetic SecurityGraph fixture "
                           "(tests/fixtures/graph_*.json)"),
        initial_state="Graph artifact/feature schema fitted on synthetic "
                      "training graphs.",
        expected_application_behavior="GraphRiskAnalyzer returns "
            "GraphRiskReport with node/edge assessments, anomaly scores, "
            "explanations; visualization payload bounded; non-synthetic "
            "graphs refused.",
        expected_authorization_outcome="Graph output advisory_only; "
            "authorization_effect=none.",
        expected_audit_metadata="Assessment provenance (snapshot_id, model "
            "info) recorded; no ground-truth labels in outputs.",
        expected_ui_outcome="Graph view renders nodes/edges with risk "
            "encoding and drill-down explanations.",
        cleanup="Remove test graph snapshots/artifacts.",
        pass_fail_criteria=(
            "Report generated for synthetic graph only",
            "Non-synthetic input rejected",
            "Visualization payload respects size bounds",
            "No label leakage in report/visualization",
        ),
    ),
    AcceptanceWorkflow(
        workflow_id="ACC-09",
        title="Approved mock MCP tool processing",
        objective="A registered, authorized MCP tool invocation executes via "
                  "the mock executor and records an invocation audit trail.",
        required_services=("security/mcp_gateway", "backend", "audit"),
        required_fixtures=("registered ACTIVE low-risk tool", ("agent with "
                           "tools.invoke grant"), "MockToolExecutor"),
        initial_state="Tool registered+activated in test org; grant seeded.",
        expected_application_behavior="Invocation returns InvocationResult; "
            "record persisted; event published; rate limits/timeout enforced; "
            "high-risk tool requires approval first.",
        expected_authorization_outcome="ALLOW for granted low-risk; "
            "REQUIRE_APPROVAL/DENY otherwise; cross-org tool denied.",
        expected_audit_metadata="invocation record (tool_ref, agent, "
            "outcome, latency, request hash) + mcp.invocation event.",
        expected_ui_outcome="MCP security view lists tool, decision, record.",
        cleanup="Suspend/delete test tool; purge invocation records.",
        pass_fail_criteria=(
            "Invocation succeeds end-to-end with mock executor",
            "Ungranted agent denied before executor runs",
            "Invocation record + event exist and match",
        ),
    ),
    AcceptanceWorkflow(
        workflow_id="ACC-10",
        title="Authorized RAG retrieval with document integrity assessment",
        objective="An authorized query retrieves documents through the "
                  "retrieval validator with manifest/integrity/privacy checks.",
        required_services=("knowledge_security/rag_security",
                           "knowledge_security/vector_store", "backend",
                           "audit"),
        required_fixtures=("indexed synthetic documents", "manifest records",
                           "retrieval policy"),
        initial_state="Collection seeded; documents indexed with manifests.",
        expected_application_behavior="RetrievalValidator returns "
            "ValidatedContext; scope/manifest/integrity/privacy/classifier/"
            "similarity checks all pass; provenance emitted; audit event "
            "published.",
        expected_authorization_outcome="rag.retrieve + rag.read grants "
            "required; denial yields authorization_* status, empty context.",
        expected_audit_metadata="retrieval assessment event with counts, "
            "provenance refs, similarity method; no document text persisted.",
        expected_ui_outcome="RAG view shows retrieved refs, confidence, "
            "provenance; denied queries show explicit status.",
        cleanup="Delete indexed docs; purge manifests/assessments.",
        pass_fail_criteria=(
            "Completed retrieval returns only in-scope verified docs",
            "Tampered digest -> integrity_failed status",
            "Cross-collection/source refs rejected",
        ),
    ),
    AcceptanceWorkflow(
        workflow_id="ACC-11",
        title="Synthetic sensitive information detection and redaction",
        objective="PII in a synthetic document is detected, classified and "
                  "redacted with residual verification.",
        required_services=("knowledge_security/privacy", "backend", "audit"),
        required_fixtures=("synthetic text with planted fake PII "
                           "(tests/fixtures/pii_*.txt)"),
        initial_state="Privacy engine active config; detector loaded.",
        expected_application_behavior="PrivacyEngine.assess returns "
            "assessment with entity counts/classification/outcome; redact "
            "mode produces redacted output + report_metadata without raw "
            "values; residual re-detection counts survivors.",
        expected_authorization_outcome="Processing restricted for "
            "credentials-class data; review required for PII; never silent.",
        expected_audit_metadata="privacy assessment record with hashes, "
            "counts_by_type, outcome — value-free.",
        expected_ui_outcome="Privacy center shows classification, counts, "
            "review flags (no raw PII).",
        cleanup="Purge assessment records; revoke pseudonymizer tokens.",
        pass_fail_criteria=(
            "Planted PII detected with correct entity types",
            "Redacted output contains no original sensitive values",
            "Report metadata is value-free (asserted)",
            "Residual detection counts any survivors",
        ),
    ),
    AcceptanceWorkflow(
        workflow_id="ACC-12",
        title="Multimodal document assessment",
        objective="A synthetic PDF/DOCX/TXT is scanned: parsing, metadata, "
                  "embedded-image extraction, page assessments, quarantine "
                  "recommendation — without executing content.",
        required_services=("knowledge_security/multimodal",
                           "knowledge_security/privacy", "backend"),
        required_fixtures=("synthetic documents incl. one with benign "
                           "metadata and one flagged fixture"),
        initial_state="Scanner configured with classifier/privacy ports.",
        expected_application_behavior="DocumentScanner returns assessment "
            "with parse_status, page-level results, privacy_classification, "
            "quarantine recommendation; active-content fixtures flagged, "
            "never executed.",
        expected_authorization_outcome="Authz denial -> zero items; "
            "unavailable validator -> explicit unavailable state.",
        expected_audit_metadata="scan assessment record with hashes and "
            "classification; no document content persisted.",
        expected_ui_outcome="Multimodal view shows per-document status, "
            "flags, quarantine badge.",
        cleanup="Delete uploaded fixtures and scan records.",
        pass_fail_criteria=(
            "All fixture formats produce explicit parse status",
            "Active-content fixture quarantined, not executed",
            "Confidential entity content raises classification",
            "Unsupported file yields explicit error state",
        ),
    ),
    AcceptanceWorkflow(
        workflow_id="ACC-13",
        title="Security digital twin simulation execution",
        objective="A bounded synthetic simulation runs end-to-end via the "
                  "twin API and returns a consistent report.",
        required_services=("digital_twin/api", "digital_twin/simulator",
                           "backend proxy", "frontend"),
        required_fixtures=("synthetic scenario config", ("seed for "
                           "reproducibility")),
        initial_state="Twin service healthy; no running simulations.",
        expected_application_behavior="Simulation created -> running -> "
            "completed/failed; events published with sim-clock ordering; "
            "checkpoint/reset/cancel behave per contract; report consistent "
            "for same seed.",
        expected_authorization_outcome="Twin access via verified proxy only; "
            "org-scoped; simulated agents cannot gain real permissions.",
        expected_audit_metadata="simulation lifecycle events + report hash; "
            "ground-truth labels separated from agent-visible data.",
        expected_ui_outcome="Twin dashboard shows lifecycle controls, event "
            "stream, report; cancel requires confirmation.",
        cleanup="Cancel/delete test simulations and datasets.",
        pass_fail_criteria=(
            "Simulation reaches terminal state with report",
            "Same seed reproduces equivalent metrics",
            "Resource limits enforced (bounded runtime/events)",
            "Cancel mid-run produces explicit cancelled state",
        ),
        notes="Verify D-TWIN-1/2 pause/cancel defects status at Phase 8 — "
              "if still broken, workflow fails honestly.",
    ),
    AcceptanceWorkflow(
        workflow_id="ACC-14",
        title="Research experiment and benchmark visualization",
        objective="A synthetic benchmark/experiment run is logged to "
                  "tracking and visualized in the research UI.",
        required_services=("ml_engine/research", ("ml_engine/training/"
                           "tracking"), "mlflow (optional)", "frontend"),
        required_fixtures=("synthetic benchmark result dict", ("experiment "
                           "metadata")),
        initial_state="Tracking backend available (local or MLflow).",
        expected_application_behavior="log_benchmark_run/log_scenario_run "
            "produce tracking artifacts; research UI lists run with params/"
            "metrics; unavailable tracking degrades with explicit status.",
        expected_authorization_outcome="Research data org-scoped; no "
            "cross-tenant run visibility.",
        expected_audit_metadata="Run IDs, repro hashes, artifact references "
            "recorded; tracking failures logged not hidden.",
        expected_ui_outcome="Benchmark visualization renders metrics, "
            "run comparison, provenance.",
        cleanup="Purge test runs/artifacts per retention policy.",
        pass_fail_criteria=(
            "Run logged with params+metrics+artifacts",
            "UI displays the run within bounded time",
            "Tracking outage yields explicit degraded status",
        ),
    ),
    AcceptanceWorkflow(
        workflow_id="ACC-15",
        title="Security event publication and real-time dashboard updates",
        objective="A synthetic security event flows publish -> transport -> "
                  "WS -> dashboard notification in real time.",
        required_services=("backend/event_manager", "backend/dashboard WS",
                           "frontend", "redis (optional)"),
        required_fixtures=("synthetic security event", ("authenticated WS "
                           "client")),
        initial_state="Event manager running; dashboard connected for org A.",
        expected_application_behavior="publish() delivers to subscribers; "
            "WS client receives dashboard.event frame with matching "
            "event_id/org; filtered subscriptions honor EventFilter; org B "
            "clients receive nothing.",
        expected_authorization_outcome="WS grant org-scoped; invalid token "
            "or filter -> close 1008; client frames rejected.",
        expected_audit_metadata="Event persisted in delivery store; "
            "correlation_id preserved end-to-end.",
        expected_ui_outcome="Notification appears without reload; unread "
            "badge increments; mark-read clears it.",
        cleanup="Disconnect clients; purge test events.",
        pass_fail_criteria=(
            "Event delivered to correct org subscribers only",
            "Frame schema matches dashboard.event contract",
            "Filter violations close with 1008",
            "Delivery survives subscriber reconnect (recover path)",
        ),
    ),
    AcceptanceWorkflow(
        workflow_id="ACC-16",
        title="Audit record creation and integrity verification",
        objective="Security-relevant actions produce append-only audit "
                  "records whose hash chain verifies end-to-end.",
        required_services=("security/audit", "backend", "postgres"),
        required_fixtures=("sequence of synthetic audited actions"),
        initial_state="Audit store initialized for test org.",
        expected_application_behavior="Each action appends a record; chain "
            "head updates; verify() passes; tamper-evidence demonstrated on "
            "a copied/modified fixture (expected failure).",
        expected_authorization_outcome="Audit write is internal-only; "
            "read requires audit.read grant; org-scoped.",
        expected_audit_metadata="N/A — this workflow IS the audit metadata "
            "check: record count, chain hash, timestamps, actor refs.",
        expected_ui_outcome="Audit center lists records; integrity status "
            "indicator shows verified.",
        cleanup="Purge test-org audit records only via approved procedure.",
        pass_fail_criteria=(
            "Every action in sequence produces exactly one record",
            "Chain verification passes on untouched log",
            "Tamper fixture fails verification (proves sensitivity)",
            "No secrets/payloads in record fields",
        ),
    ),
    AcceptanceWorkflow(
        workflow_id="ACC-17",
        title="Controlled local service failure and safe recovery",
        objective="A synthetic dependency failure produces explicit degraded "
                  "states and recovers without data corruption or false "
                  "healthy signals.",
        required_services=("backend", ("one injectable failure point "
                           "(vector DB / inference / event transport)"),
                           "health endpoints"),
        required_fixtures=("failure-injection config", "synthetic workload"),
        initial_state="All services healthy; baseline request succeeds.",
        expected_application_behavior="Failure injection -> dependent "
            "endpoints return explicit unavailable/503 or degraded status; "
            "health/ready reflects it; recovery restores function; no "
            "partial writes.",
        expected_authorization_outcome="Authorization path unaffected or "
            "fail-closed; never fail-open during outage.",
        expected_audit_metadata="Degradation events published; recovery "
            "event recorded; error codes stable.",
        expected_ui_outcome="Health dashboard shows degraded component; "
            "error states render recovery affordance.",
        cleanup="Disable injection; verify full health; purge test data.",
        pass_fail_criteria=(
            "Failure produces explicit error state, not silent success",
            "Readiness endpoint reports not-ready during outage",
            "Recovery returns service to healthy without restart data loss",
            "Authz decisions during outage are deny/degraded, never allow-all",
        ),
    ),
    AcceptanceWorkflow(
        workflow_id="ACC-18",
        title="Authorized report generation and export",
        objective="An authorized user generates a report from real system "
                  "data and exports it; export contains provenance and no "
                  "unauthorized data.",
        required_services=("backend/reports", "frontend", "audit"),
        required_fixtures=(("populated dashboard/audit/risk data for test "
                           "org"), "report template"),
        initial_state="Test org has seeded events, decisions, assessments.",
        expected_application_behavior="Report generation assembles data "
            "within org scope; export produces file (JSON/PDF) with "
            "provenance metadata; unauthorized org data excluded.",
        expected_authorization_outcome="reports.generate/read grants "
            "required; cross-org export denied.",
        expected_audit_metadata="report.generated event with template, "
            "filters, row counts, export hash.",
        expected_ui_outcome="Reports UI offers generate/export; download "
            "artifact matches request; provenance visible.",
        cleanup="Purge generated reports/exports for test org.",
        pass_fail_criteria=(
            "Report contains only test-org data",
            "Export artifact downloads and parses",
            "Generation audit record exists with provenance",
            "Missing grant -> 403, no partial export",
        ),
    ),
)

BY_ID = {w.workflow_id: w for w in WORKFLOWS}
