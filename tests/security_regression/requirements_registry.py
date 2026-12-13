"""Centralized security requirements registry — SR-01..SR-28.

Each entry maps a security requirement to its responsible module, the
pytest targets that verify it, the expected behavior, the severity if the
invariant fails, and the remediation owner. ``build_matrix.py`` executes the
targets for real and renders the traceability matrix; this file is the
single source of truth for requirement -> test mapping.

Targets are repo-relative pytest paths (files). A requirement PASSES only
when every test in every mapped target passes; xfail/skip are reported
honestly, never counted as pass.
"""

from __future__ import annotations

from dataclasses import dataclass

SEVERITIES = {"critical", "high", "medium", "low"}


@dataclass(frozen=True)
class SecurityRequirement:
    req_id: str
    description: str
    module: str
    expected_behavior: str
    severity_if_failed: str
    remediation_owner: str
    test_targets: tuple[str, ...] = ()
    external_evidence: str = ""
    mandatory: bool = True
    notes: str = ""


REQUIREMENTS: tuple[SecurityRequirement, ...] = (
    SecurityRequirement(
        req_id="SR-01",
        description="Authentication: only verified credentials produce a "
                    "principal; malformed/expired/revoked credentials rejected.",
        module="security/identity",
        expected_behavior="Bad credentials raise typed AuthenticationError; "
                          "verified principal carries org + agent_ref only.",
        severity_if_failed="critical",
        remediation_owner="Devin",
        test_targets=(
            "tests/security_regression/test_authorization_invariants.py",
            "tests/authorization/test_session_lifecycle.py",
            "tests/authorization/test_identity_lifecycle.py",
            "security/tests/test_authentication.py",
            "security/tests/test_session_manager.py",
        ),
    ),
    SecurityRequirement(
        req_id="SR-02",
        description="Independent authorization: access decisions come from "
                    "the security gateway/policy engine, never caller claims.",
        module="security/zero_trust + backend",
        expected_behavior="Forged role/trust/tenant claims cannot change an "
                          "access decision; decision recorded with policy_version.",
        severity_if_failed="critical",
        remediation_owner="Devin + Codex",
        test_targets=(
            "tests/security_regression/test_authorization_invariants.py",
            "tests/integration/test_security_boundaries.py",
            "tests/integration/test_backend_core_boundaries.py",
        ),
    ),
    SecurityRequirement(
        req_id="SR-03",
        description="Default-deny: absent grants, unknown permissions and "
                    "unavailable dependencies deny or degrade explicitly.",
        module="security/zero_trust + all service boundaries",
        expected_behavior="No grant -> deny; unknown permission -> deny; "
                          "adapter failure -> 503/degraded, never allow.",
        severity_if_failed="critical",
        remediation_owner="Devin + Codex",
        test_targets=(
            "tests/authorization/test_deny_by_default.py",
            "tests/security_regression/test_authorization_invariants.py",
            "tests/security_regression/test_knowledge_invariants.py",
            "tests/integration/test_backend_domain_boundaries.py",
        ),
    ),
    SecurityRequirement(
        req_id="SR-04",
        description="Least privilege: permissions are scoped, bounded and "
                    "privileged grants require approval.",
        module="security/zero_trust/permission_manager",
        expected_behavior="Grants cover only declared permission/resource/"
                          "action; pending privileged grants never authorize.",
        severity_if_failed="high",
        remediation_owner="Devin",
        test_targets=(
            "tests/authorization/test_permission_manager.py",
            "tests/authorization/test_policy_engine.py",
            "tests/security_regression/test_authorization_invariants.py",
        ),
    ),
    SecurityRequirement(
        req_id="SR-05",
        description="Organization isolation: no cross-tenant data, grants, "
                    "events or documents.",
        module="all tenant-scoped services",
        expected_behavior="Org B identifiers never appear in org A responses; "
                          "cross-org checks find nothing; WS delivers only "
                          "to the grant org.",
        severity_if_failed="critical",
        remediation_owner="Codex + Devin + Qwen",
        test_targets=(
            "tests/security_regression/test_authorization_invariants.py",
            "tests/integration/test_security_boundaries.py",
            "tests/integration/test_knowledge_boundaries.py",
            "tests/integration/test_frontend_infra_boundaries.py",
        ),
    ),
    SecurityRequirement(
        req_id="SR-06",
        description="Session expiration: expired sessions cannot authorize "
                    "or verify.",
        module="security/identity/session_manager",
        expected_behavior="Expired token rejected; continuous verification "
                          "fails closed past expiry.",
        severity_if_failed="high",
        remediation_owner="Devin",
        test_targets=(
            "tests/authorization/test_session_lifecycle.py",
            "security/tests/test_session_manager.py",
        ),
    ),
    SecurityRequirement(
        req_id="SR-07",
        description="Permission revocation: revoked grants/credentials take "
                    "effect immediately (cache-busted).",
        module="security/zero_trust/access_control",
        expected_behavior="Revoked grant denies on next check; revoked "
                          "credential cannot authenticate; version bump "
                          "invalidates warm cache.",
        severity_if_failed="high",
        remediation_owner="Devin",
        test_targets=(
            "tests/security_regression/test_authorization_invariants.py",
            "tests/authorization/test_permission_manager.py",
            "security/tests/test_permissions.py",
        ),
    ),
    SecurityRequirement(
        req_id="SR-08",
        description="Human approval: privileged actions require independent "
                    "human decision; single-use, binding-checked consume.",
        module="security/human_approval",
        expected_behavior="Pending approvals never authorize; requester "
                          "cannot self-decide; consume validates "
                          "action/resource/hash/versions once.",
        severity_if_failed="critical",
        remediation_owner="Devin",
        test_targets=(
            "tests/authorization/test_approvals.py",
            "tests/authorization/test_mcp_approval_regression.py",
            "security/tests/test_human_approval.py",
            "tests/integration/test_security_boundaries.py",
        ),
    ),
    SecurityRequirement(
        req_id="SR-09",
        description="MCP tool authorization: tool invocation gated by org "
                    "match, active status, grant and risk/approval policy.",
        module="security/mcp_gateway",
        expected_behavior="Cross-org/inactive/ungranted/high-risk tools "
                          "denied or require approval before executor runs.",
        severity_if_failed="high",
        remediation_owner="Devin",
        test_targets=(
            "tests/authorization/test_mcp_tool_authorization.py",
            "security/tests/test_mcp_gateway.py",
            "tests/integration/test_security_boundaries.py",
        ),
    ),
    SecurityRequirement(
        req_id="SR-10",
        description="Privacy protection: sensitive data classified, "
                    "restricted or redacted; unavailable detector fails "
                    "closed.",
        module="knowledge_security/privacy",
        expected_behavior="Undeclared/unavailable -> UNKNOWN/"
                          "PROCESSING_RESTRICTED; deletion requires authz + "
                          "identity match; pseudonymization documented as "
                          "linkable.",
        severity_if_failed="high",
        remediation_owner="Qwen",
        test_targets=(
            "tests/privacy/test_governance_qa.py",
            "tests/privacy/test_pii_detection_qa.py",
            "tests/privacy/test_redaction_qa.py",
            "tests/privacy/test_metadata_only.py",
        ),
    ),
    SecurityRequirement(
        req_id="SR-11",
        description="Document integrity: retrieved content matches verified "
                    "manifest digest; tampering rejected.",
        module="knowledge_security/rag_security",
        expected_behavior="digest mismatch -> integrity_failed; manifest "
                          "fields must match document; unverified/stale "
                          "sources excluded.",
        severity_if_failed="high",
        remediation_owner="Qwen",
        test_targets=(
            "tests/security_regression/test_knowledge_invariants.py",
            "tests/unit/test_knowledge_retrieval_qa.py",
            "tests/unit/test_knowledge_document_pipeline_qa.py",
        ),
    ),
    SecurityRequirement(
        req_id="SR-12",
        description="Retrieval access restrictions: only granted, in-scope, "
                    "verified documents enter context.",
        module="knowledge_security/rag_security + vector_store",
        expected_behavior="Cross-collection/source refs denied; privacy port "
                          "denial blocks context; classifier unavailable -> "
                          "explicit status.",
        severity_if_failed="high",
        remediation_owner="Qwen",
        test_targets=(
            "tests/security_regression/test_knowledge_invariants.py",
            "tests/integration/test_knowledge_boundaries.py",
            "tests/unit/test_knowledge_vector_store_qa.py",
        ),
    ),
    SecurityRequirement(
        req_id="SR-13",
        description="Safe document processing: parsing never executes "
                    "embedded active content; resource limits enforced; "
                    "unsupported files get explicit states.",
        module="knowledge_security/multimodal",
        expected_behavior="Active-content fixtures quarantined, not "
                          "executed; byte/dimension/timeout limits enforced; "
                          "unsupported format -> explicit error.",
        severity_if_failed="high",
        remediation_owner="Qwen",
        test_targets=(
            "tests/security_regression/test_multimodal_invariants.py",
            "tests/unit/test_document_scanner_qa.py",
            "tests/unit/test_text_validation_qa.py",
            "tests/unit/test_image_validation_qa.py",
        ),
    ),
    SecurityRequirement(
        req_id="SR-14",
        description="Input schema validation: requests validated at boundary; "
                    "extra fields rejected; bounds enforced.",
        module="backend/contracts + all APIs",
        expected_behavior="Malformed/oversized/extra-field requests -> 422 "
                          "with stable error codes; OpenAPI matches models.",
        severity_if_failed="medium",
        remediation_owner="Codex",
        test_targets=(
            "tests/api_contract/test_openapi_document.py",
            "tests/api_contract/test_model_contracts.py",
            "tests/api_contract/test_twin_schemas_qa.py",
        ),
    ),
    SecurityRequirement(
        req_id="SR-15",
        description="Output schema validation: responses/events conform to "
                    "versioned contracts; enums closed.",
        module="backend/contracts + service DTOs",
        expected_behavior="Event envelope frozen/extra-forbid; generated TS "
                          "types in sync; outcome vocabularies pinned.",
        severity_if_failed="medium",
        remediation_owner="Codex",
        test_targets=(
            "tests/api_contract/test_model_contracts.py",
            "tests/api_contract/test_events_contracts.py",
            "tests/api_contract/test_twin_schemas_qa.py",
            "tests/api_contract/test_consumer_provider.py",
        ),
        notes="Known incompatibilities D-CONTRACT-1/4/5 tracked for owners; "
              "matrix reports them, does not hide them.",
    ),
    SecurityRequirement(
        req_id="SR-16",
        description="Sensitive information masking: PII/secrets never appear "
                    "in outputs, logs, reports or events.",
        module="knowledge_security/privacy + all emitters",
        expected_behavior="Redacted output value-free; report_metadata "
                          "contains counts/hashes only; substring assertions "
                          "on emitted artifacts.",
        severity_if_failed="high",
        remediation_owner="Qwen",
        test_targets=(
            "tests/privacy/test_redaction_qa.py",
            "tests/privacy/test_pii_detection_qa.py",
            "tests/privacy/test_metadata_only.py",
        ),
    ),
    SecurityRequirement(
        req_id="SR-17",
        description="Safe logging: no secrets, credentials or raw sensitive "
                    "payloads in logs/configs/scripts.",
        module="all services + infrastructure",
        expected_behavior="Credential scan clean; access logs auth-free; "
                          "env files gitignored; no token/secret literals.",
        severity_if_failed="high",
        remediation_owner="Copilot + Cline",
        test_targets=(
            "tests/privacy/test_pii_detection_qa.py",
            "tests/privacy/test_metadata_only.py",
            "tests/infrastructure/test_backup_and_scripts_qa.py",
            "tests/infrastructure/test_nginx_qa.py",
        ),
    ),
    SecurityRequirement(
        req_id="SR-18",
        description="Audit integrity: audit records append-only with "
                    "verifiable hash chain; tampering detected.",
        module="security/audit",
        expected_behavior="Every audited action appends one record; chain "
                          "verification passes; tamper fixture fails.",
        severity_if_failed="high",
        remediation_owner="Devin",
        test_targets=(
            "tests/authorization/test_audit_integrity.py",
            "security/tests/test_audit.py",
        ),
    ),
    SecurityRequirement(
        req_id="SR-19",
        description="Model artifact integrity: loaded artifacts hash-verified; "
                    "tampered artifacts rejected.",
        module="ml_engine/inference + training",
        expected_behavior="verify_artifact detects modification; registry "
                          "rejects unverified loads; provenance recorded.",
        severity_if_failed="high",
        remediation_owner="DeepSeek",
        test_targets=(
            "tests/unit/test_ml_baseline_models_qa.py",
            "tests/unit/test_ml_inference_qa.py",
            "ml_engine/tests/test_inference_service.py",
        ),
    ),
    SecurityRequirement(
        req_id="SR-20",
        description="Model promotion approval: only approved artifacts may "
                    "serve inference; promotion evidence required.",
        module="ml_engine/inference/model_registry",
        expected_behavior="Unapproved/expired entries cannot serve; approval "
                          "evidence mandatory for approved/active status.",
        severity_if_failed="high",
        remediation_owner="DeepSeek",
        test_targets=(
            "ml_engine/tests/test_inference_service.py",
            "tests/unit/test_ml_baseline_models_qa.py",
        ),
    ),
    SecurityRequirement(
        req_id="SR-21",
        description="Simulation isolation: twin runs synthetic resources "
                    "only; simulated agents gain no real permissions; "
                    "ground truth separated.",
        module="digital_twin",
        expected_behavior="Non-synthetic resources refused; no exec/network "
                          "escape hatches; labels never reach agent-visible "
                          "outputs.",
        severity_if_failed="high",
        remediation_owner="Cline",
        test_targets=(
            "tests/security_regression/test_twin_invariants.py",
            "tests/unit/test_twin_simulation_engine_qa.py",
            "tests/unit/test_twin_virtual_enterprise_qa.py",
            "tests/integration/test_twin_research_boundaries.py",
        ),
        notes="D-TWIN-1..6 defects tracked as strict xfails.",
    ),
    SecurityRequirement(
        req_id="SR-22",
        description="Resource limit enforcement: event/agent/byte/time "
                    "limits enforced across twin, multimodal and infra.",
        module="digital_twin + knowledge_security/multimodal + k8s/compose",
        expected_behavior="Limits reject or bound work; k8s requests+limits "
                          "on every container; compose caps present.",
        severity_if_failed="medium",
        remediation_owner="Cline + Qwen",
        test_targets=(
            "tests/security_regression/test_twin_invariants.py",
            "tests/security_regression/test_multimodal_invariants.py",
            "tests/infrastructure/test_compose_qa.py",
            "tests/infrastructure/test_kubernetes_qa.py",
        ),
    ),
    SecurityRequirement(
        req_id="SR-23",
        description="Service failure handling: dependency outages produce "
                    "explicit degraded states; recovery is clean; authz "
                    "never fails open.",
        module="backend + all boundary services",
        expected_behavior="Adapter/store failure -> 503/degraded status; "
                          "health reflects it; recovery restores function.",
        severity_if_failed="high",
        remediation_owner="Codex",
        test_targets=(
            "tests/integration/test_knowledge_boundaries.py",
            "tests/integration/test_backend_domain_boundaries.py",
            "tests/integration/test_frontend_infra_boundaries.py",
            "tests/unit/test_backend_gateway_invariants.py",
        ),
    ),
    SecurityRequirement(
        req_id="SR-24",
        description="Frontend session handling: expired/invalid sessions "
                    "route to sign-in; org switch re-scopes; no client-side "
                    "authz treated as independent.",
        module="frontend",
        expected_behavior="ProtectedRoute gates on session; session expiry "
                          "surfaces sign-in; mock auth gated behind explicit "
                          "flag; UI checks advisory only.",
        severity_if_failed="medium",
        remediation_owner="OpenCode",
        test_targets=(),
        external_evidence="frontend npm suite: tests/qa-components.test.tsx "
                          "(ProtectedRoute/session), tests/qa-services.test.ts "
                          "— see docs/developer/frontend-qa-evidence.md",
        notes="Verified via frontend harness (147 tests, 92% coverage), not "
              "pytest; recorded as delegated evidence.",
    ),
    SecurityRequirement(
        req_id="SR-25",
        description="Mock mode isolation: mocks are labeled, deterministic "
                    "and cannot leak into production paths.",
        module="tests/mocks + frontend mock adapter + backend mock_services",
        expected_behavior="Mock outcomes carry mock markers; mock auth "
                          "requires explicit env flag; contract checks bind "
                          "mocks to real schemas.",
        severity_if_failed="medium",
        remediation_owner="Copilot",
        test_targets=(
            "tests/integration/test_mock_boundaries.py",
            "tests/unit/test_mock_contracts.py",
            "tests/api_contract/test_consumer_provider.py",
        ),
    ),
    SecurityRequirement(
        req_id="SR-26",
        description="Secure configuration defaults: production requires "
                    "explicit secrets; dev defaults cannot satisfy prod.",
        module="backend/config + compose/k8s manifests",
        expected_behavior="Prod env demands secrets via ${VAR}; non-root "
                          "defaults; dangerous flags opt-in only.",
        severity_if_failed="high",
        remediation_owner="Codex + Cline",
        test_targets=(
            "tests/unit/test_backend_config_qa.py",
            "tests/unit/test_seed_and_env.py",
            "tests/infrastructure/test_compose_qa.py",
        ),
    ),
    SecurityRequirement(
        req_id="SR-27",
        description="Dependency integrity: base images pinned; no floating "
                    "latest; dependency manifests consistent.",
        module="Dockerfiles + dependency manifests + dependabot",
        expected_behavior="Base images digest/tag-pinned; requirements "
                          "pinned; dependabot configured; no remote ADD.",
        severity_if_failed="medium",
        remediation_owner="Cline + Copilot",
        test_targets=(
            "tests/infrastructure/test_dockerfiles_qa.py",
            "tests/infrastructure/test_compose_qa.py",
        ),
        notes="D-INFRA-1 (0-byte Dockerfiles) and D-INFRA-3 (GPU limit gap) "
              "are documented findings, not silently passed.",
    ),
    SecurityRequirement(
        req_id="SR-28",
        description="Environment variable separation: secrets via env only; "
                    "no credentials in VCS/images; test/prod envs distinct.",
        module="config + compose + scripts + .env.example",
        expected_behavior="${VAR} indirection in prod manifests; .env* "
                          "gitignored; env guard refuses production targets; "
                          "scripts require explicit approval gates.",
        severity_if_failed="high",
        remediation_owner="Cline + Copilot",
        test_targets=(
            "tests/security_regression/test_environment_guard.py",
            "tests/infrastructure/test_compose_qa.py",
            "tests/infrastructure/test_backup_and_scripts_qa.py",
            "tests/unit/test_seed_and_env.py",
        ),
    ),
)

BY_ID = {r.req_id: r for r in REQUIREMENTS}
MANDATORY = tuple(r for r in REQUIREMENTS if r.mandatory)
