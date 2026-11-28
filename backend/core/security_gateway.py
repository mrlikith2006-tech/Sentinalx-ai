from backend.contracts.interfaces import Decision, InferenceRequest
from backend.core.exceptions import ApiError


class MockGateway:
    """Closed until the Zero Trust owner supplies a credential verifier."""

    async def evaluate(self, request: InferenceRequest, credential: str) -> Decision:
        raise ApiError(503, "dependency_unavailable", "Identity verification unavailable")
