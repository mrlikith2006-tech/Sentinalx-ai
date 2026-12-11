# MCP Gateway & Human Approval — QA Traceability Matrix

Phase 7 defensive regression coverage for `security/mcp_gateway/` and
`security/human_approval/` (Devin, Phase 2). All tests use synthetic
fixtures only: in-memory stores, `FakeIdentity`, `CountingExecutor`,
`MockToolExecutor` (allowlisted harmless tools: `echo`, `add`,
`current_time_utc`, `synthetic.review`). No network, no real MCP
servers, no command execution.

## Test locations

| Suite | File | Tests |
|---|---|---|
| MCP authorizer + invoke pipeline | `tests/authorization/test_mcp_tool_authorization.py` | 32 |
| MCP/approval regression (this matrix) | `tests/authorization/test_mcp_approval_regression.py` | 34 + 2 xfail |
| Approval lifecycle | `tests/authorization/test_approvals.py` | 31 |
| Mandatory invariants | `tests/security_regression/test_authorization_invariants.py` | 27 |

## MCP requirements → tests

| # | Requirement | Covering tests |
|---|---|---|
| 1 | MCP server/tool registration | `TestToolRegistrationAndMetadata::test_tool_name_must_match_pattern`, `test_tool_field_bounds_enforced`, `test_same_tool_name_allowed_per_tenant`; `TestToolRegistryGuards` (agent registration forbidden, duplicate rejected) |
| 2 | Approved tool registration | `TestToolRegistryGuards::test_agent_cannot_register_or_manage_tools`, `test_high_risk_tool_auto_requires_approval`; activate/suspend/reinstate/revoke transitions in `test_suspend_reinstate_revoke_cycle` |
| 3 | Tool metadata validation | `test_tool_name_must_match_pattern`, `test_tool_field_bounds_enforced`, `test_schema_size_limit_enforced`, `test_tool_count_limit_per_org`, `test_schema_is_safe_rejects_remote_refs` |
| 4 | Tool input schema validation | `TestInvokePipeline::test_schema_violation_denied`; `TestValidationEdges::test_arguments_too_large_denied`, `test_unserializable_arguments_denied`, `test_invalid_registered_schema_fails_closed`, `test_remote_ref_schema_fails_closed` (xfail D-MCP-1) |
| 5 | Tool output validation | `TestInvokePipeline::test_output_schema_violation_denied`; `TestValidationEdges::test_result_too_large_denied`, `test_unserializable_result_denied` |
| 6 | Agent-to-tool permission evaluation | `TestToolAuthorizer` (all 7 tests); grant scoping `test_grant_scoped_to_other_tool_denies` |
| 7 | Independent authorization | `TestInvokePipeline::test_no_grant_denied_before_execution`, `test_missing_authorizer_denies`; `TestAuthorizationIndependence::test_authorizer_failure_fails_closed` (xfail D-MCP-2) |
| 8 | Tool invocation limits | `TestInvokePipeline::test_rate_limit_denies`; `TestInvocationLimits::test_per_agent_ceiling_across_tools` |
| 9 | Tool execution timeouts | `TestInvokePipeline::test_executor_timeout_contained`; `TestInvocationLimits::test_executor_timeout_is_bounded` |
| 10 | Resource limit enforcement | `test_arguments_too_large_denied`, `test_result_too_large_denied`, `test_tool_count_limit_per_org`, `test_schema_size_limit_enforced`, `test_unserializable_*` |
| 11 | Tool suspension | `TestToolRegistryGuards::test_suspended_tool_cannot_execute`; `test_suspend_reinstate_revoke_cycle`, `test_suspend_and_reinstate_require_human` |
| 12 | Tool revocation | `TestToolRegistryGuards::test_revoked_tool_is_terminal`; `test_suspend_reinstate_revoke_cycle` (terminal re-activate/revoke rejected) |
| 13 | Organization-level tool isolation | `TestToolAuthorizer::test_cross_tenant_tool_denied`; `test_cross_tenant_tool_invisible_to_gateway`, `test_same_tool_name_allowed_per_tenant`, `test_tool_count_limit_per_org` (per-org), `TestInvokePipeline::test_cross_org_invocation_history_isolated` |
| 14 | MCP service unavailability | `TestInvokePipeline` (`test_no_identity_port_denies`, `test_authentication_failure_denies`, `test_approval_port_failure_fails_closed`, `test_missing_executor_denies`); `TestUnavailabilityAndAudit::test_every_missing_dependency_denies`, `test_executor_service_unavailable_outcome`, `test_mock_executor_refuses_non_allowlisted_tool` |
| 15 | Tool invocation audit events | `TestInvokePipeline::test_happy_path_executes_and_audits`; `test_denied_invocations_are_audited_with_hash_only`, `test_invocation_events_published_to_sink`, `test_registry_events_record_lifecycle` |

## Human approval requirements → tests

| # | Requirement | Covering tests |
|---|---|---|
| 1 | Approval request creation | `TestCreation` (binding, scope, service requester, TTL bounds); `test_context_summary_persisted_in_view` |
| 2 | Reviewer assignment | `test_assigned_reviewer_enforced_and_recorded`; `TestDecision::test_assigned_reviewer_enforced`, `test_admin_scope_overrides_assignment` |
| 3 | Approval scope validation | `TestCreation::test_create_requires_request_scope`, `test_ttl_bounds_enforced`; `TestDecision::test_human_without_review_scope_denied` |
| 4 | Approval/rejection decisions | `TestDecision::test_human_reviewer_approves`, `test_agent_cannot_decide`, `test_self_approval_forbidden`, `test_decide_terminal_state_invalid` |
| 5 | Approval expiration | `TestDecision::test_expired_pending_cannot_be_decided`; `TestCancelRevokeExpire::test_expire_due_sweeps_pending_and_approved`, `TestConsume::test_expired_approved_cannot_be_consumed`; `test_expired_pending_cannot_be_decided` |
| 6 | Approval cancellation | `TestCancelRevokeExpire::test_requester_can_cancel`, `test_admin_can_cancel_foreign_request`, `test_unrelated_cannot_cancel`; `test_rejected_and_cancelled_emit_events` |
| 7 | Approval revocation | `TestCancelRevokeExpire::test_revoke_approved_requires_admin_human`; `test_revoked_approved_emits_event` |
| 8 | Single-use consumption | `TestConsume::test_single_use_only`, `test_pending/rejected_cannot_be_consumed`; `test_concurrent_consumes_single_winner`, `test_consumed_approval_cannot_be_reconsumed` |
| 9 | Request context consistency | `TestConsume::test_binding_mismatch_denied` (parametrized), `test_context_version_change_denied`, `test_policy_version_change_denied` |
| 10 | Concurrent approval decisions | `TestConsume::test_concurrent_decisions_conflict`; `test_concurrent_consumes_single_winner` |
| 11 | Changed permission handling | `test_context_version_change_denied`, `test_policy_version_change_denied`, `test_binding_mismatch_denied` |
| 12 | Approval history | `TestCreation::test_create_pending_with_binding` (created event); `test_history_is_org_scoped`, `test_created_approved_consumed_event_sequence`, `test_rejected_and_cancelled_emit_events`, `test_revoked_approved_emits_event` |
| 13 | Approval event publication | `TestWorkflowAndViews::test_notifier_failure_does_not_block`, `test_mcp_approval_port_adapter`; `test_event_sink_failure_blocks_operation`, all `*_emit_events`/`event_sequence` tests |

## Security invariants verified

- **Mock tools cannot perform protected operations without independent
  authorization** — `test_denied_paths_never_reach_executor` (3 denial
  classes × counting executor = 0 executions),
  `test_mock_executor_refuses_non_allowlisted_tool` (allowlist enforced
  inside the mock itself).
- **Tool output cannot grant permissions or modify policies** —
  `test_tool_output_is_inert_data` (verbatim data return; grant store
  byte-identical before/after; unrelated `admin.access` check still
  denied). The gateway exposes no policy-mutation surface — it holds
  only registry/authorizer/validator/executor/identity/approval ports.
- **Audit integrity** — arguments stored as SHA-256 only
  (`test_denied_invocations_are_audited_with_hash_only`), canary string
  verified absent from persisted records.

## Confirmed defects (strict xfail — owner: Devin, `security/`)

| ID | Severity | Defect | Evidence |
|---|---|---|---|
| D-MCP-1 | Medium | `schema_is_safe()` (remote-`$ref`/depth/size guard) is defined in `tool_validator.py` but never called. A remote-`$ref` input schema registers successfully; `invoke()` then raises an unhandled `jsonschema ReferencingError`, escaping the "never raises for policy outcomes" contract. | `test_remote_ref_schema_fails_closed` (xfail) |
| D-MCP-2 | Medium | `McpGateway.invoke()` does not wrap `authorizer.authorize()`; an authorizer exception propagates to the caller instead of producing a fail-closed `authorization_unavailable` denial — asymmetric with approval/executor ports which are contained. | `test_authorizer_failure_fails_closed` (xfail) |

Both xfails are `strict=True`: they XPASS-fail once fixed, forcing
triage. No `security/` files were modified (ownership boundary).

## Reproduce

```bash
# Full centralized suite
python -m pytest tests/ -q

# This matrix only
python -m pytest tests/authorization/test_mcp_approval_regression.py -v

# Coverage of the two target modules (with Devin's owner suite)
python -m pytest tests/authorization tests/security_regression security/tests \
    -q --cov=security.mcp_gateway --cov=security.human_approval \
    --cov-report=term-missing
```

Machine-readable run summary is written to `tests/reports/latest-run.json`
after every `pytest tests/` invocation (see root `conftest.py`).
