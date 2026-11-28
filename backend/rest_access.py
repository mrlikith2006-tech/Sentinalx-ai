import asyncio
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials

from backend.api import bearer
from backend.contracts.gateway import Identity
from backend.core.exceptions import ApiError, public_adapter_error

Credential = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]


def permitted(action: str):
    async def verify(request: Request, auth: Credential) -> Identity:
        if auth is None:
            raise ApiError(401, "unauthenticated", "Bearer credential required")
        return await verify_access(request, auth.credentials, action, None)
    return verify


async def verify_access(request: Request, credential: str, action: str, resource: UUID | None) -> Identity:
    access = request.app.state.api_access
    if access is None:
        raise ApiError(503, "dependency_unavailable", "Access service unavailable")
    try:
        async with asyncio.timeout(3):
            identity = Identity.model_validate(await access.authenticate(credential))
            if await access.authorize(identity, action, resource) is not True:
                raise ApiError(403, "authorization_denied", "Request denied")
    except ApiError as exc:
        raise public_adapter_error(exc) from None
    except Exception:  # noqa: BLE001 - fail closed if the identity or policy adapter fails
        raise ApiError(503, "dependency_unavailable", "Access service unavailable") from None
    return identity
