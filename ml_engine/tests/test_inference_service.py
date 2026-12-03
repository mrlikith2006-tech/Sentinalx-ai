"""Approved-model inference and registry tests.

Every fixture is synthetic: the model is a small, dependency-free linear text
classifier whose parameters are stored as auditable JSON. No test downloads a
model, executes remote code or uses a real organization, device or dataset.
"""
from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from ml_engine.inference import inference_service as service_module
from ml_engine.inference.inference_service import (
    ERROR_ADAPTER_UNAVAILABLE,
    ERROR_MODEL_NOT_FOUND,
    ERROR_RESOURCE_LIMIT,
    ERROR_TIMEOUT,
    AdapterOutput,
    AdapterUnavailable,
    BehavioralAnomalyAssessmentRequest,
    BehaviorEventInput,
    ClassificationItem,
    ClaudeCodeInferencePort,
    CollaborativeCaseInput,
    CollaborativeSecurityAssessmentRequest,
    DevicePreference,
    DriftAssessmentRequest,
    ExplainableAIRequest,
    ExplanationEvidenceInput,
    GraphNodeInput,
    GraphRiskAssessmentRequest,
    HealthState,
    HybridSecurityAssessmentRequest,
    HybridSignalInput,
    InferenceEventKind,
    InferenceService,
    InferenceStatus,
    InMemoryEventSink,
    InputClassificationRequest,
    InputClassificationResult,
    InvalidInferenceRequest,
    PredictionOrigin,
    UncertaintyReport,
    UncertaintyTier,
    create_app,
    resolve_device,
    uncertainty_report,
)
from ml_engine.inference.model_registry import (
    RESTRICTED_ARTIFACT_FORMATS,
    SAFE_ARTIFACT_FORMATS,
    ArtifactFormat,
    ArtifactIntegrityError,
    ArtifactPathError,
    InferenceTask,
    LinearTextArtifact,
    ModelApproval,
    ModelLimits,
    ModelMetadata,
    ModelNotApproved,
    ModelRegistry,
    ModelStatus,
    RegistryConflict,
    component_artifact_hash,
    save_linear_text_artifact,
)

MODEL_ID = "synthetic-input-classifier"
ADAPTER_ID = "linear-text"


def _metadata(task: InferenceTask = InferenceTask.INPUT_CLASSIFICATION) -> ModelMetadata:
    return ModelMetadata(
        display_name="Synthetic inference model",
        description="Synthetic model used only by inference tests.",
        task=task,
        framework="synthetic-test",
        limitations=("Synthetic parameters only; no production evidence.",),
    )


def _approval(artifact_hash: str, *, expired: bool = False) -> ModelApproval:
    now = datetime.now(UTC)
    if expired:
        return ModelApproval(
            approval_id="approval-expired",
            approved_by="synthetic-reviewer",
            approved_at=now - timedelta(days=2),
            artifact_hash=artifact_hash,
            expires_at=now - timedelta(days=1),
        )
    return ModelApproval(
        approval_id="approval-synthetic",
        approved_by="synthetic-reviewer",
        approved_at=now - timedelta(hours=1),
        artifact_hash=artifact_hash,
        expires_at=now + timedelta(days=1),
    )


def _linear_artifact(
    *,
    model_id: str = MODEL_ID,
    model_version: str = "1.0.0",
    malicious_weight: float = 2.0,
) -> LinearTextArtifact:
    return LinearTextArtifact(
        model_id=model_id,
        model_version=model_version,
        labels=("benign", "malicious"),
        vocabulary={"safe": 0, "hello": 1, "attack": 2, "malware": 3},
        weights=(
            (0.4, 0.2, -1.0, -0.8),
            (-0.4, -0.2, malicious_weight, 1.6),
        ),
        bias=(0.1, -0.1),
        risk_scores={"benign": 0.05, "malicious": 0.95},
        description="Synthetic linear classifier for inference tests.",
        limitations=("Synthetic parameters only.",),
    )


def _register(
    service: InferenceService,
    artifact_root: Path,
    *,
    model_id: str = MODEL_ID,
    model_version: str = "1.0.0",
    artifact: LinearTextArtifact | None = None,
    approval: bool = True,
    limits: ModelLimits | None = None,
):
    artifact = artifact or _linear_artifact(
        model_id=model_id, model_version=model_version
    )
    filename = f"{model_id}-{model_version}.json"
    saved = save_linear_text_artifact(artifact_root / filename, artifact)
    return service.register_linear_text(
        artifact_path=filename,
        model_id=model_id,
        model_version=model_version,
        metadata=_metadata(),
        approval=_approval(saved.artifact_hash) if approval else None,
        limits=limits,
    )


def _mock_requests() -> list[Any]:
    now = datetime.now(UTC)
    return [
        InputClassificationRequest(
            model_id="mock-model", texts=("hello",), allow_mock=True
        ),
        HybridSecurityAssessmentRequest(
            model_id="mock-model",
            allow_mock=True,
            signals=(
                HybridSignalInput(
                    detector_id="synthetic-detector", risk=0.4, confidence=0.8
                ),
            ),
        ),
        BehavioralAnomalyAssessmentRequest(
            model_id="mock-model",
            allow_mock=True,
            events=(
                BehaviorEventInput(
                    entity_id="entity-1", features={"rate": 1.5}
                ),
            ),
        ),
        GraphRiskAssessmentRequest(
            model_id="mock-model",
            allow_mock=True,
            graph_organization_id="org-synthetic",
            snapshot_id="snapshot-1",
            cutoff=now,
            nodes=(
                GraphNodeInput(
                    node_id="node-1",
                    node_type="device",
                    organization_id="org-synthetic",
                    observed_at=now,
                ),
            ),
        ),
        DriftAssessmentRequest(
            model_id="mock-model",
            allow_mock=True,
            reference={"feature": (0.1, 0.2, 0.3)},
            current={"feature": (0.2, 0.2, 0.4)},
        ),
        ExplainableAIRequest(
            model_id="mock-model",
            allow_mock=True,
            subject_id="subject-1",
            evidence=(
                ExplanationEvidenceInput(
                    evidence_id="evidence-1",
                    label="Synthetic factor",
                    contribution=0.4,
                ),
            ),
        ),
        CollaborativeSecurityAssessmentRequest(
            model_id="mock-model",
            allow_mock=True,
            case=CollaborativeCaseInput(
                subject_ref=uuid4(), threat={"detector": "synthetic"}
            ),
        ),
    ]


@pytest.fixture()
def artifact_root(tmp_path: Path) -> Path:
    root = tmp_path / "artifacts"
    root.mkdir()
    return root


@pytest.fixture()
def registry(tmp_path: Path, artifact_root: Path) -> ModelRegistry:
    return ModelRegistry(tmp_path / "registry.json", artifact_root)


@pytest.fixture()
def event_sink() -> InMemoryEventSink:
    return InMemoryEventSink()


@pytest.fixture()
def service(
    registry: ModelRegistry, event_sink: InMemoryEventSink
) -> InferenceService:
    created = InferenceService(
        registry,
        allow_mock=True,
        event_sink=event_sink,
        default_timeout_seconds=5.0,
    )
    yield created
    created.shutdown()


def test_linear_artifact_hash_is_stable_and_parameter_bound(tmp_path: Path) -> None:
    artifact = _linear_artifact()
    saved = save_linear_text_artifact(tmp_path / "model.json", artifact)
    assert saved.artifact_hash == artifact.compute_hash()
    assert saved.with_hash().artifact_hash == saved.artifact_hash
    changed = artifact.model_copy(
        update={
            "weights": (
                (0.4, 0.2, -1.0, -0.8),
                (-0.4, -0.2, 9.0, 1.6),
            )
        }
    )
    assert changed.compute_hash() != saved.artifact_hash


def test_unsafe_formats_are_not_part_of_the_safe_surface() -> None:
    values = {item.value for item in ArtifactFormat}
    assert {"pickle", "joblib"}.isdisjoint(values)
    assert ArtifactFormat.TORCH_STATE_DICT in RESTRICTED_ARTIFACT_FORMATS
    assert ArtifactFormat.TORCH_STATE_DICT not in SAFE_ARTIFACT_FORMATS


def test_register_rejects_tampered_artifact(
    registry: ModelRegistry, artifact_root: Path
) -> None:
    artifact = _linear_artifact()
    path = artifact_root / "tampered.json"
    saved = save_linear_text_artifact(path, artifact)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["weights"][1][2] = 99.0
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ArtifactIntegrityError):
        registry.register_artifact(
            model_id=artifact.model_id,
            model_version=artifact.model_version,
            task=InferenceTask.INPUT_CLASSIFICATION,
            artifact_format=ArtifactFormat.LINEAR_TEXT_JSON,
            artifact_path="tampered.json",
            metadata=_metadata(),
            adapter_id=ADAPTER_ID,
            approval=_approval(saved.artifact_hash),
        )


def test_register_rejects_path_traversal(
    registry: ModelRegistry, tmp_path: Path
) -> None:
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    with pytest.raises(ArtifactPathError):
        registry.register_artifact(
            model_id=MODEL_ID,
            model_version="1.0.0",
            task=InferenceTask.INPUT_CLASSIFICATION,
            artifact_format=ArtifactFormat.GENERIC_JSON,
            artifact_path="../outside.json",
            metadata=_metadata(),
            adapter_id=ADAPTER_ID,
        )


def test_restricted_format_requires_explicit_enablement(
    registry: ModelRegistry,
) -> None:
    with pytest.raises(ArtifactIntegrityError) as excinfo:
        registry.register_artifact(
            model_id="synthetic-graph-model",
            model_version="1.0.0",
            task=InferenceTask.GRAPH_RISK,
            artifact_format=ArtifactFormat.TORCH_STATE_DICT,
            artifact_path="graph",
            metadata=_metadata(InferenceTask.GRAPH_RISK),
            adapter_id="graph-artifact",
        )
    assert "restricted" in str(excinfo.value)


def test_restricted_format_can_be_explicitly_enabled(
    tmp_path: Path, artifact_root: Path
) -> None:
    permissive = ModelRegistry(
        tmp_path / "permissive.json",
        artifact_root,
        allow_restricted_formats=True,
    )
    graph_dir = artifact_root / "graph"
    graph_dir.mkdir()
    (graph_dir / "manifest.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ArtifactIntegrityError) as excinfo:
        permissive.register_artifact(
            model_id="synthetic-graph-model",
            model_version="1.0.0",
            task=InferenceTask.GRAPH_RISK,
            artifact_format=ArtifactFormat.TORCH_STATE_DICT,
            artifact_path="graph",
            metadata=_metadata(InferenceTask.GRAPH_RISK),
            adapter_id="graph-artifact",
        )
    assert "restricted artifact format is disabled" not in str(excinfo.value)


def test_register_requires_approval_to_cover_the_artifact(
    registry: ModelRegistry, artifact_root: Path
) -> None:
    artifact = _linear_artifact()
    save_linear_text_artifact(artifact_root / "model.json", artifact)
    with pytest.raises(ModelNotApproved):
        registry.register_artifact(
            model_id=artifact.model_id,
            model_version=artifact.model_version,
            task=InferenceTask.INPUT_CLASSIFICATION,
            artifact_format=ArtifactFormat.LINEAR_TEXT_JSON,
            artifact_path="model.json",
            metadata=_metadata(),
            adapter_id=ADAPTER_ID,
            approval=_approval("sha256:" + "a" * 64),
        )


def test_registry_file_is_reviewable_json(
    service: InferenceService, artifact_root: Path, tmp_path: Path
) -> None:
    _register(service, artifact_root)
    payload = json.loads(
        (tmp_path / "registry.json").read_text(encoding="utf-8")
    )
    assert payload["registry"] == "sentinelai-x-inference-models"
    assert payload["revision"] >= 1
    entry = payload["entries"][0]
    assert entry["advisory_only"] is True
    assert entry["authorization_effect"] == "none"
    assert entry["status"] == "approved"
    assert entry["artifact_hash"].startswith("sha256:")
    assert payload["lifecycle_events"][0]["action"] == "registered"


def test_registry_refuses_silent_version_replacement(
    service: InferenceService, artifact_root: Path
) -> None:
    _register(service, artifact_root)
    with pytest.raises(RegistryConflict):
        _register(
            service,
            artifact_root,
            artifact=_linear_artifact(malicious_weight=3.0),
        )


def test_lifecycle_promotion_rollback_and_rejection(
    service: InferenceService, artifact_root: Path
) -> None:
    first = _register(service, artifact_root, model_version="1.0.0")
    second = _register(service, artifact_root, model_version="1.1.0")
    registry = service.registry

    initial = registry.promote(
        MODEL_ID,
        "1.0.0",
        _approval(first.entry.artifact_hash),
        actor_ref="synthetic-reviewer",
        reason="synthetic initial activation",
    )
    assert initial.action == "promoted"
    assert initial.entry.status is ModelStatus.ACTIVE

    promoted = registry.promote(
        MODEL_ID,
        "1.1.0",
        _approval(second.entry.artifact_hash),
        actor_ref="synthetic-reviewer",
        reason="synthetic canary",
    )
    assert promoted.action == "promoted"
    assert promoted.entry.status is ModelStatus.ACTIVE
    assert promoted.previous_version == "1.0.0"

    rolled = registry.rollback(
        MODEL_ID,
        "1.0.0",
        _approval(first.entry.artifact_hash),
        actor_ref="synthetic-reviewer",
        reason="synthetic regression",
    )
    assert rolled.action == "rolled_back"
    assert rolled.entry.status is ModelStatus.ACTIVE
    assert rolled.previous_version == "1.1.0"

    deprecated = registry.deprecate(
        MODEL_ID, "1.1.0", actor_ref="synthetic-reviewer", reason="superseded"
    )
    assert deprecated.action == "deprecated"
    assert deprecated.entry.status is ModelStatus.DEPRECATED

    rejected = registry.reject(
        MODEL_ID, "1.1.0", actor_ref="synthetic-reviewer", reason="withdrawn"
    )
    assert rejected.action == "rejected"
    assert rejected.entry.status is ModelStatus.REJECTED

    actions = [event.action.value for event in registry.lifecycle(model_id=MODEL_ID)]
    assert actions[:2] == ["registered", "registered"]
    assert {"promoted", "rolled_back", "deprecated", "rejected"} <= set(actions)


def test_genuine_model_inference_is_explicitly_advisory(
    service: InferenceService, artifact_root: Path
) -> None:
    _register(service, artifact_root)
    result = service.input_classification(
        InputClassificationRequest(
            model_id=MODEL_ID,
            texts=("hello safe", "attack malware"),
            organization_id=uuid4(),
        )
    )
    assert result.status is InferenceStatus.OK
    assert result.origin is PredictionOrigin.MODEL
    assert result.service_available is True
    assert result.model_loaded is True
    assert result.mock is False
    assert result.advisory_only is True
    assert result.authorization_evaluated is False
    assert result.authorization_effect == "none"
    assert result.decision_authority == "external_security_gateway"
    assert result.model_version == "1.0.0"
    assert result.artifact_hash.startswith("sha256:")
    assert len(result.items) == 2
    assert result.items[1].label == "malicious"
    assert result.risk_score == pytest.approx(
        max(item.risk_score for item in result.items)
    )
    assert result.uncertainty.confidence == pytest.approx(
        1.0 - result.uncertainty.score
    )
    assert sum(result.items[0].probabilities.values()) == pytest.approx(1.0)
    roundtrip = InputClassificationResult.model_validate_json(
        result.model_dump_json()
    )
    assert roundtrip.result_hash == result.result_hash
    payload = result.model_dump(mode="json")
    payload["risk_score"] = 0.01
    with pytest.raises(ValueError, match="result_hash"):
        InputClassificationResult.model_validate(payload)


def test_uncertainty_report_rejects_inconsistent_values() -> None:
    report = uncertainty_report(0.9, method="synthetic")
    assert report.tier is UncertaintyTier.HIGH
    assert report.confidence == pytest.approx(0.1)
    with pytest.raises(ValueError):
        UncertaintyReport(
            score=0.9,
            tier=UncertaintyTier.LOW,
            confidence=0.1,
            method="synthetic",
            interpretation="inconsistent",
        )
    with pytest.raises(ValueError):
        UncertaintyReport(
            score=0.5,
            tier=UncertaintyTier.MODERATE,
            confidence=0.9,
            method="synthetic",
            interpretation="inconsistent",
        )


def test_unapproved_model_returns_unavailable(
    service: InferenceService, artifact_root: Path
) -> None:
    registration = _register(service, artifact_root, approval=False)
    assert registration.entry.status is ModelStatus.REGISTERED
    result = service.input_classification(
        InputClassificationRequest(model_id=MODEL_ID, texts=("hello",))
    )
    assert result.status is InferenceStatus.UNAVAILABLE
    assert result.origin is PredictionOrigin.UNAVAILABLE
    assert result.reason_code == ERROR_MODEL_NOT_FOUND


def test_missing_model_is_an_explicit_unavailable_state(
    service: InferenceService,
) -> None:
    result = service.input_classification(
        InputClassificationRequest(model_id="absent-model", texts=("hello",))
    )
    assert result.status is InferenceStatus.UNAVAILABLE
    assert result.origin is PredictionOrigin.UNAVAILABLE
    assert result.service_available is False
    assert result.risk_score is None
    assert result.confidence == 0.0
    assert result.uncertainty.score == 1.0
    assert result.reason_code == ERROR_MODEL_NOT_FOUND
    assert "not a negative classification" in result.uncertainty.interpretation


def test_mock_inference_requires_service_and_request_opt_in(
    artifact_root: Path, tmp_path: Path
) -> None:
    disabled_registry = ModelRegistry(
        tmp_path / "disabled-registry.json", artifact_root
    )
    disabled = InferenceService(disabled_registry)
    try:
        result = disabled.input_classification(
            InputClassificationRequest(
                model_id="absent-model", texts=("hello",), allow_mock=True
            )
        )
        assert result.origin is PredictionOrigin.UNAVAILABLE
        assert result.mock is False
    finally:
        disabled.shutdown()

    enabled_registry = ModelRegistry(
        tmp_path / "enabled-registry.json", artifact_root
    )
    enabled = InferenceService(enabled_registry, allow_mock=True)
    try:
        result = enabled.input_classification(
            InputClassificationRequest(
                model_id="absent-model", texts=("hello",), allow_mock=True
            )
        )
        assert result.status is InferenceStatus.DEGRADED
        assert result.origin is PredictionOrigin.MOCK
        assert result.mock is True
        assert result.details["warning"]
        assert "mock_response" in result.uncertainty.reasons
    finally:
        enabled.shutdown()


def test_batch_inference_and_service_limits(
    service: InferenceService, artifact_root: Path
) -> None:
    _register(service, artifact_root)
    results = service.infer_batch(
        [
            InputClassificationRequest(
                model_id=MODEL_ID, texts=("safe hello",)
            ),
            InputClassificationRequest(model_id=MODEL_ID, texts=("attack",)),
        ]
    )
    assert [item.origin for item in results] == [PredictionOrigin.MODEL] * 2
    with pytest.raises(InvalidInferenceRequest):
        service.infer_batch(
            [
                InputClassificationRequest(
                    model_id=MODEL_ID, texts=("safe",)
                )
                for _ in range(service.max_batch_size + 1)
            ]
        )


def test_model_limits_produce_explicit_unavailable(
    service: InferenceService, artifact_root: Path
) -> None:
    _register(
        service,
        artifact_root,
        limits=ModelLimits(max_batch_size=1),
    )
    result = service.input_classification(
        InputClassificationRequest(
            model_id=MODEL_ID, texts=("safe", "attack")
        )
    )
    assert result.status is InferenceStatus.UNAVAILABLE
    assert result.reason_code == ERROR_RESOURCE_LIMIT


def test_fallback_uses_previous_approved_version(
    service: InferenceService, artifact_root: Path
) -> None:
    _register(service, artifact_root, model_version="1.0.0")
    newer = _register(service, artifact_root, model_version="1.1.0")
    service.registry.promote(
        MODEL_ID,
        "1.1.0",
        _approval(newer.entry.artifact_hash),
        actor_ref="synthetic-reviewer",
        reason="synthetic canary",
    )
    path = artifact_root / f"{MODEL_ID}-1.1.0.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["weights"][1][2] = 50.0
    path.write_text(json.dumps(payload), encoding="utf-8")

    result = service.input_classification(
        InputClassificationRequest(
            model_id=MODEL_ID,
            texts=("attack malware",),
            allow_fallback=True,
        )
    )
    assert result.status is InferenceStatus.DEGRADED
    assert result.origin is PredictionOrigin.MODEL
    assert result.model_version == "1.0.0"
    assert result.fallback is not None
    assert result.fallback.used is True
    assert result.fallback.from_model_version == "1.1.0"
    assert result.fallback.to_model_version == "1.0.0"
    assert service.metrics().fallbacks == 1


def test_timeout_produces_explicit_unavailable_result(
    service: InferenceService,
) -> None:
    def slow_predictor(handle: Any, request: Any) -> AdapterOutput:
        time.sleep(0.3)
        return AdapterOutput(
            items=(),
            uncertainty=uncertainty_report(0.0, method="synthetic"),
            label="benign",
            risk_score=0.0,
            confidence=1.0,
        )

    expected_hash = component_artifact_hash(
        model_id="synthetic-slow-component",
        model_version="1.0.0",
        task=InferenceTask.INPUT_CLASSIFICATION,
        adapter_id="slow-component",
    )
    registration = service.register_component(
        model_id="synthetic-slow-component",
        model_version="1.0.0",
        task=InferenceTask.INPUT_CLASSIFICATION,
        adapter_id="slow-component",
        predictor=slow_predictor,
        approval=_approval(expected_hash),
    )
    assert registration.entry.status is ModelStatus.APPROVED
    result = service.input_classification(
        InputClassificationRequest(
            model_id="synthetic-slow-component",
            texts=("hello",),
            timeout_seconds=0.05,
        )
    )
    assert result.status is InferenceStatus.UNAVAILABLE
    assert result.reason_code == ERROR_TIMEOUT
    assert service.metrics().timeouts == 1


def test_device_preferences_fail_closed(
    service: InferenceService,
    artifact_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(service_module, "_cuda_available", lambda: False)
    monkeypatch.setattr(service_module, "_mps_available", lambda: False)
    assert resolve_device("auto", ("cpu",)) == "cpu"
    with pytest.raises(AdapterUnavailable):
        resolve_device("cuda", ("cpu",))
    with pytest.raises(AdapterUnavailable):
        resolve_device("cuda", ("cuda",))

    _register(service, artifact_root)
    result = service.input_classification(
        InputClassificationRequest(
            model_id=MODEL_ID,
            texts=("hello",),
            device=DevicePreference.CUDA,
        )
    )
    assert result.status is InferenceStatus.UNAVAILABLE
    assert result.reason_code == ERROR_ADAPTER_UNAVAILABLE


def test_health_readiness_catalog_and_metrics(
    service: InferenceService, artifact_root: Path
) -> None:
    empty = service.health()
    assert empty.state is HealthState.DEGRADED
    assert empty.models_loadable == 0
    assert empty.models_loaded == 0
    assert service.readiness().ready is False

    _register(service, artifact_root)
    health = service.health()
    assert health.state is HealthState.HEALTHY
    assert health.models_registered == 1
    assert health.models_loadable == 1
    ready = service.readiness()
    assert ready.ready is True
    assert ready.checks["approved_models_available"] is True

    catalog = service.catalog()
    assert len(catalog) == 1
    assert catalog[0].approved is True
    assert catalog[0].loadable is True
    assert catalog[0].loaded is False
    info = service.model_info(MODEL_ID)
    assert info.model_version == "1.0.0"

    service.input_classification(
        InputClassificationRequest(model_id=MODEL_ID, texts=("hello",))
    )
    metrics = service.metrics()
    assert metrics.total_requests == 1
    assert metrics.completed == 1
    assert metrics.by_task["input_classification"].count == 1
    assert metrics.by_model[f"{MODEL_ID}@1.0.0"].count == 1
    assert service.health().models_loaded == 1


def test_events_are_published_and_sink_failures_are_bounded(
    artifact_root: Path, tmp_path: Path
) -> None:
    sink = InMemoryEventSink()
    registry = ModelRegistry(tmp_path / "events-registry.json", artifact_root)
    service = InferenceService(registry, event_sink=sink)
    try:
        _register(service, artifact_root)
        service.input_classification(
            InputClassificationRequest(model_id=MODEL_ID, texts=("hello",))
        )
        kinds = [event.kind for event in sink.events()]
        assert InferenceEventKind.MODEL_LOADED in kinds
        assert InferenceEventKind.INFERENCE_COMPLETED in kinds
        completed = sink.events()[-1]
        assert completed.advisory_only is True
        assert completed.authorization_evaluated is False
    finally:
        service.shutdown()

    class FailingSink:
        def publish(self, event: Any) -> None:
            raise RuntimeError("synthetic sink failure")

    failing_registry = ModelRegistry(
        tmp_path / "failing-registry.json", artifact_root
    )
    failing = InferenceService(failing_registry, event_sink=FailingSink())
    try:
        _register(failing, artifact_root)
        result = failing.input_classification(
            InputClassificationRequest(model_id=MODEL_ID, texts=("hello",))
        )
        assert result.status is InferenceStatus.OK
        assert failing.health().event_sink_errors >= 1
        assert failing.metrics().event_publication_errors >= 1
    finally:
        failing.shutdown()


def test_async_inference_and_batch(
    service: InferenceService, artifact_root: Path
) -> None:
    _register(service, artifact_root)
    request = InputClassificationRequest(
        model_id=MODEL_ID, texts=("hello",)
    )
    result = asyncio.run(service.infer_async(request))
    assert result.origin is PredictionOrigin.MODEL
    batch = asyncio.run(service.infer_batch_async([request, request]))
    assert len(batch) == 2
    assert all(item.origin is PredictionOrigin.MODEL for item in batch)


def test_every_task_contract_has_an_explicit_mock_path(
    service: InferenceService,
) -> None:
    for request in _mock_requests():
        result = service.infer(request)
        assert result.task is request.task
        assert result.status is InferenceStatus.DEGRADED
        assert result.origin is PredictionOrigin.MOCK
        assert result.mock is True
        assert result.advisory_only is True
        assert result.authorization_evaluated is False
        assert result.authorization_effect == "none"


def test_component_registration_is_hash_bound(
    service: InferenceService,
) -> None:
    def predictor(handle: Any, request: Any) -> AdapterOutput:
        texts = getattr(request, "texts", ())
        return AdapterOutput(
            items=tuple(
                ClassificationItem(
                    input_index=index,
                    label="benign",
                    risk_score=0.1,
                    confidence=0.9,
                    probabilities={"benign": 0.9, "malicious": 0.1},
                    uncertainty=uncertainty_report(0.1, method="component"),
                )
                for index, _ in enumerate(texts)
            ),
            uncertainty=uncertainty_report(0.1, method="component"),
            label="benign",
            risk_score=0.1,
            confidence=0.9,
            probabilities={"benign": 0.9, "malicious": 0.1},
        )

    expected = component_artifact_hash(
        model_id="synthetic-component",
        model_version="1.0.0",
        task=InferenceTask.INPUT_CLASSIFICATION,
        adapter_id="synthetic-component",
    )
    with pytest.raises(ModelNotApproved):
        service.register_component(
            model_id="synthetic-component",
            model_version="1.0.0",
            task=InferenceTask.INPUT_CLASSIFICATION,
            adapter_id="synthetic-component",
            predictor=predictor,
            approval=_approval("sha256:" + "b" * 64),
        )
    registration = service.register_component(
        model_id="synthetic-component",
        model_version="1.0.0",
        task=InferenceTask.INPUT_CLASSIFICATION,
        adapter_id="synthetic-component",
        predictor=predictor,
        approval=_approval(expected),
    )
    assert registration.entry.artifact_hash == expected
    result = service.input_classification(
        InputClassificationRequest(
            model_id="synthetic-component", texts=("hello",)
        )
    )
    assert result.status is InferenceStatus.OK
    assert result.origin is PredictionOrigin.MODEL
    assert result.adapter_id == "synthetic-component"
    assert result.items[0].label == "benign"


def test_service_satisfies_the_claude_code_port(
    service: InferenceService,
) -> None:
    assert isinstance(service, ClaudeCodeInferencePort)


def test_fastapi_health_catalog_and_inference_routes(
    service: InferenceService, artifact_root: Path
) -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    _register(service, artifact_root)
    client = TestClient(create_app(service))

    health = client.get("/healthz")
    assert health.status_code == 200
    assert health.json()["state"] == "healthy"
    assert health.json()["advisory_only"] is True
    assert health.json()["authorization_effect"] == "none"

    ready = client.get("/readyz")
    assert ready.status_code == 200
    assert ready.json()["ready"] is True

    assert client.get("/v1/models").status_code == 200
    assert client.get(f"/v1/models/{MODEL_ID}").status_code == 200

    generic = client.post(
        "/v1/inference",
        json={
            "task": "input_classification",
            "model_id": MODEL_ID,
            "texts": ["hello"],
        },
    )
    assert generic.status_code == 200
    assert generic.json()["origin"] == "model"
    assert generic.json()["status"] == "ok"

    typed = client.post(
        "/v1/inference/input-classification",
        json={"model_id": MODEL_ID, "texts": ["attack"]},
    )
    assert typed.status_code == 200
    assert typed.json()["items"][0]["label"] == "malicious"

    batch = client.post(
        "/v1/inference/batch",
        json={
            "requests": [
                {
                    "task": "input_classification",
                    "model_id": MODEL_ID,
                    "texts": ["hello"],
                }
            ]
        },
    )
    assert batch.status_code == 200
    assert len(batch.json()) == 1

    assert client.get("/v1/metrics").status_code == 200
    assert client.get("/openapi.json").status_code == 200

    missing = client.get("/v1/models/absent-model")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "model_not_found"

    invalid = client.post(
        "/v1/inference/input-classification",
        json={"model_id": MODEL_ID, "texts": []},
    )
    assert invalid.status_code == 422


def test_admin_routes_require_a_configured_token(
    service: InferenceService, artifact_root: Path
) -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    _register(service, artifact_root)
    open_client = TestClient(create_app(service))
    absent = open_client.post(
        f"/v1/admin/models/{MODEL_ID}/1.0.0/deprecate",
        json={"actor_ref": "synthetic-reviewer"},
    )
    assert absent.status_code == 404

    guarded = TestClient(create_app(service, admin_token="test-secret"))
    unauthorized = guarded.post(
        f"/v1/admin/models/{MODEL_ID}/1.0.0/deprecate",
        json={"actor_ref": "synthetic-reviewer"},
    )
    assert unauthorized.status_code == 401

    authorized = guarded.post(
        f"/v1/admin/models/{MODEL_ID}/1.0.0/deprecate",
        headers={"X-Admin-Token": "test-secret"},
        json={"actor_ref": "synthetic-reviewer", "reason": "synthetic test"},
    )
    assert authorized.status_code == 200
    assert authorized.json()["action"] == "deprecated"


def test_admin_promotion_requires_approval_evidence(
    service: InferenceService, artifact_root: Path
) -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    _register(service, artifact_root)
    client = TestClient(create_app(service, admin_token="test-secret"))
    response = client.post(
        f"/v1/admin/models/{MODEL_ID}/1.0.0/promote",
        headers={"X-Admin-Token": "test-secret"},
        json={"actor_ref": "synthetic-reviewer"},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_request"
