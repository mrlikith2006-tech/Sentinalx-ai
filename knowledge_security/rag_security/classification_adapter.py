"""Reuse Phase 3 classification contracts; no detectors or final service wiring."""
from collections.abc import Awaitable, Callable

from backend.contracts.gateway import Identity
from ml_engine.inference.inference_service import (
    InferenceStatus,
    InputClassificationRequest,
    InputClassificationResult,
    PredictionOrigin,
)
from ml_engine.inference.model_registry import InferenceTask
from ml_engine.training.schema import SecurityCategory

from .contracts import Document, RagRequest
from .retrieval_validator import DefensiveFinding


class DeepSeekClassificationAdapter:
    def __init__(self, infer: Callable[[InputClassificationRequest], Awaitable[InputClassificationResult]],
                 model_id: str, model_version: str):
        self.infer, self.model_id, self.model_version = infer, model_id, model_version

    async def __call__(self, identity: Identity, request: RagRequest, documents: tuple[Document, ...]) -> DefensiveFinding:
        call = InputClassificationRequest(request_id=request.request_id, organization_id=identity.organization_id,
            correlation_id=request.request_id, model_id=self.model_id, model_version=self.model_version,
            texts=tuple(d.text for d in documents), allow_fallback=False, allow_mock=False, include_details=False,
            timeout_seconds=2.0)
        raw = await self.infer(call)
        result = InputClassificationResult.model_validate(raw.model_dump())
        valid = (result.request_id == call.request_id and result.organization_id == identity.organization_id
            and result.correlation_id == call.correlation_id and result.task == InferenceTask.INPUT_CLASSIFICATION
            and result.model_id == self.model_id and result.model_version == self.model_version
            and result.origin == PredictionOrigin.MODEL and not result.mock and result.status == InferenceStatus.OK
            and result.service_available and result.model_loaded and result.artifact_hash is not None
            and len(result.items) == len(documents) and sorted(item.input_index for item in result.items) == list(range(len(documents))))
        if not valid:
            return DefensiveFinding(category=SecurityCategory.UNKNOWN, confidence=0.0, origin="unavailable")
        labels = tuple(SecurityCategory(item.label) for item in result.items)
        category = next((label for label in labels if label != SecurityCategory.BENIGN), SecurityCategory.BENIGN)
        return DefensiveFinding(category=category, confidence=min(result.confidence, *(item.confidence for item in result.items)),
                                origin="model", evidence_ref=result.result_id)
