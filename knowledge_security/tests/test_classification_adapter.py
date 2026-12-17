import asyncio
from uuid import uuid4

import pytest

from knowledge_security.rag_security.classification_adapter import (
    DeepSeekClassificationAdapter,
)
from knowledge_security.research.retrieval_evaluation import SyntheticCollection
from ml_engine.inference.inference_service import (
    ClassificationItem,
    InferenceStatus,
    InputClassificationResult,
    PredictionOrigin,
    uncertainty_report,
)
from ml_engine.training.schema import SecurityCategory


@pytest.mark.parametrize("case", ["benign", "suspicious", "tenant", "version", "index", "mock", "unavailable"])
def test_phase3_contract_mapping(case):
    async def run():
        env = SyntheticCollection()
        async def infer(request):
            assert not request.allow_mock and not request.allow_fallback
            uncertainty = uncertainty_report(0.1, method="synthetic-fixture")
            # Contract fixture only; no trained-model performance is claimed.
            item = ClassificationItem(input_index=1 if case == "index" else 0,
                label="SUSPICIOUS_INPUT" if case == "suspicious" else "BENIGN",
                risk_score=0.1, confidence=0.9, uncertainty=uncertainty)
            return InputClassificationResult(request_id=request.request_id,
                organization_id=uuid4() if case == "tenant" else request.organization_id,
                correlation_id=request.correlation_id, task=request.task,
                status=InferenceStatus.UNAVAILABLE if case == "unavailable" else InferenceStatus.OK,
                origin=PredictionOrigin.UNAVAILABLE if case == "unavailable" else PredictionOrigin.MOCK if case == "mock" else PredictionOrigin.MODEL,
                service_available=case != "unavailable", model_id=request.model_id,
                model_version="2.0.0" if case == "version" else request.model_version,
                artifact_hash="sha256:"+"1"*64, model_loaded=True, confidence=0.9, uncertainty=uncertainty,
                items=(item,), mock=case == "mock")
        adapter = DeepSeekClassificationAdapter(infer, "synthetic-classifier", "1.0.0")
        finding = await adapter(env.identity, env.request(), env.documents[:1])
        if case in {"benign", "suspicious"}:
            assert finding.origin == "model"
            assert finding.category == (SecurityCategory.BENIGN if case == "benign" else SecurityCategory.SUSPICIOUS_INPUT)
        else:
            assert finding.origin == "unavailable"
    asyncio.run(run())
