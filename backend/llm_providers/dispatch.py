"""Internal, one-use dispatch scope issued after independent authorization."""
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from backend.contracts.gateway import Context
from backend.contracts.interfaces import InferenceRequest
from backend.llm_providers.base import DispatchRejected


@dataclass
class _Permit:
    context: Context
    request: InferenceRequest
    active: bool = True


_current: ContextVar[_Permit | None] = ContextVar("provider_dispatch", default=None)


@contextmanager
def _authorized_dispatch(context: Context, request: InferenceRequest) -> Iterator[None]:
    permit = _Permit(context, request)
    token = _current.set(permit)
    try:
        yield
    finally:
        permit.active = False
        _current.reset(token)


def consume(context: Context, request: InferenceRequest) -> None:
    permit = _current.get()
    if permit is None or not permit.active or permit.context is not context or permit.request is not request:
        raise DispatchRejected("Authorized gateway dispatch required")
    permit.active = False
