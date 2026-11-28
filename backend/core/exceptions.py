class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def public_adapter_error(exc: ApiError) -> ApiError:
    """Only expose statuses and messages defined by the gateway."""
    if exc.status == 401:
        return ApiError(401, "unauthenticated", "Credential rejected")
    if exc.status == 403:
        return ApiError(403, "authorization_denied", "Request denied")
    return ApiError(503, "dependency_unavailable", "Required service unavailable")
