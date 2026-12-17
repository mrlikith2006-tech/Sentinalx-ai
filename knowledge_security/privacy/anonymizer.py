"""Pseudonymization and irreversible anonymization primitives.

Terminology (deliberately strict):

- **Redaction** masks, removes, replaces or generalizes sensitive spans. It
  reduces exposure but does not by itself establish anonymity.
- **Pseudonymization** substitutes a stable token for a sensitive value via a
  keyed mapping. It is *reversible* by whoever controls the vault, so it is
  personal-data processing, not anonymization.
- **Anonymization** here means irreversible removal or semantic generalization
  with no retained mapping. Even then, residual quasi-identifiers can re-
  identify a person; no transform guarantees complete anonymity.

Reversible mappings are protected by HMAC-SHA256 tokens (stdlib `hmac`,
established primitive) plus an explicit access-control callback on resolution.
The bundled store is in-memory and non-durable — suitable for tests and single-
process evaluation only, never production retention.
"""
import hmac
from collections.abc import Callable
from hashlib import sha256

from pydantic import Field

from backend.contracts.gateway import Evidence

MIN_KEY_BYTES = 32
TOKEN_PREFIX = "PXN-"


class PseudonymToken(Evidence):
    token: str = Field(pattern=r"^PXN-[0-9a-f]{32}$")
    data_class: str
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")


class VaultStore:
    """Minimal mapping-store port. Implementations must protect stored values."""

    def get(self, token: str): ...
    def put(self, token: str, record) -> None: ...
    def delete(self, token: str) -> None: ...


class InMemoryVaultStore:
    """Non-durable development store. Values live only for the process lifetime."""

    def __init__(self):
        self._records: dict[str, tuple[str, str, str]] = {}

    def get(self, token: str):
        return self._records.get(token)

    def put(self, token: str, record) -> None:
        self._records[token] = record

    def delete(self, token: str) -> None:
        self._records.pop(token, None)


class HmacPseudonymizer:
    """Deterministic keyed pseudonyms.

    token = "PXN-" + HMAC-SHA256(key, namespace|data_class|value)[:32 hex].
    The same (namespace, data_class, value) always yields the same token, which
    is what makes replacement consistent across documents. Resolution requires
    the stored mapping *and* an explicit allow callback; the HMAC alone cannot
    be reversed.
    """

    def __init__(self, key: bytes, *, namespace: str, store: VaultStore | None = None,
                 allow: Callable[[str, str], bool] | None = None):
        if not isinstance(key, (bytes, bytearray)) or len(key) < MIN_KEY_BYTES:
            raise ValueError("invalid_pseudonym_key")
        if not namespace or len(namespace) > 64 or any(c.isspace() for c in namespace):
            raise ValueError("invalid_namespace")
        self._key = bytes(key)
        self._namespace = namespace
        self._store = store if store is not None else InMemoryVaultStore()
        self._allow = allow if allow is not None else (lambda action, token: False)

    def _token(self, data_class: str, value: str) -> str:
        message = f"{self._namespace}|{data_class}|{value}".encode()
        return TOKEN_PREFIX + hmac.new(self._key, message, sha256).hexdigest()[:32]

    def tokenize(self, *, data_class: str, value: str) -> str:
        """Return the stable token, recording the mapping on first use."""
        token = self._token(data_class, value)
        fingerprint = sha256(value.encode()).hexdigest()
        if self._store.get(token) is None:
            self._store.put(token, (data_class, fingerprint, value))
        return token

    def resolve(self, token: str) -> str | None:
        """Reversible lookup. Denied by default: `allow(action, token)` must
        explicitly permit 'pseudonym.resolve' for this token."""
        if not self._allow("pseudonym.resolve", token):
            raise PermissionError("pseudonym_resolve_denied")
        record = self._store.get(token)
        return record[2] if record else None

    def revoke(self, token: str) -> None:
        """Irreversibly drop a mapping (right-to-erasure support)."""
        self._store.delete(token)

    def fingerprint(self, data_class: str, value: str) -> str:
        return sha256(f"{self._namespace}|{data_class}|{value}".encode()).hexdigest()
