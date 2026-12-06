
from digital_twin.scenarios.normal_operations.scenario import (
    SCENARIO_REGISTRY,
    ScenarioRunner,
)


def test_all_15_scenarios_registered():
    assert len(SCENARIO_REGISTRY) == 15
    expected = {
        "routine_assistant_requests", "authorized_document_retrieval",
        "approved_mock_tool_invocation", "multi_agent_coordination",
        "session_lifecycle", "routine_policy_evaluation",
        "human_approved_access", "knowledge_repository_update",
        "routine_privacy_assessment", "normal_model_inference",
        "concurrent_agent_activity", "service_availability_changes",
        "routine_audit_events", "research_experiment_execution",
        "workload_variation"}
    assert set(SCENARIO_REGISTRY) == expected


def test_scenario_spec_completeness():
    for spec in SCENARIO_REGISTRY.values():
        assert spec.scenario_id and spec.objective and spec.initial_state
        assert spec.participants and spec.resources and spec.expected_outcomes
        assert spec.metrics and spec.seed > 0
        assert spec.time_limit_seconds > 0
        assert spec.cleanup and spec.reproducibility


def test_runner_executes_scenario():
    runner = ScenarioRunner()
    result = runner.run("routine_assistant_requests")
    assert result.scenario_id == "routine_assistant_requests"
    assert result.outcome == "pass"
    assert result.events_generated > 0
    assert result.metrics.task_completion_rate == 1.0
    assert result.reproducibility_hash
    assert "not a production benchmark" in result.notes


def test_all_scenarios_pass_and_reproducible():
    runner = ScenarioRunner()
    results = runner.run_all()
    assert len(results) == 15
    for r in results:
        assert r.outcome == "pass", r.scenario_id
        assert r.events_generated > 0


def test_reproducibility_same_seed():
    r1 = ScenarioRunner().run("session_lifecycle")
    r2 = ScenarioRunner().run("session_lifecycle")
    assert r1.reproducibility_hash == r2.reproducibility_hash
    assert r1.events_generated == r2.events_generated


def test_metrics_cover_required_measures():
    runner = ScenarioRunner()
    result = runner.run("concurrent_agent_activity")
    m = result.metrics
    # required measures present (some may be None for irrelevant scenarios)
    assert m.task_completion_rate is not None
    assert m.authorized_success_rate is not None
    assert m.false_positive_rate is not None
    assert m.avg_latency_ms is not None
    assert m.resource_events > 0
    assert m.reproducibility is not None


def test_no_adversarial_content_in_scenarios():
    """Normal-ops scenarios must not embed attack/payload language."""
    banned = ["exploit", "payload", "attack", "inject", "jailbreak", "exfiltrat"]
    for spec in SCENARIO_REGISTRY.values():
        blob = (spec.objective + spec.initial_state + str(spec.workload)).lower()
        for b in banned:
            assert b not in blob, (spec.scenario_id, b)
