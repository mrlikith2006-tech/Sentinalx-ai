from typing import Literal, Protocol
from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import RedisError

from backend.database.models import ServiceHealth
from backend.database.repository import OrganizationRepository

Health = Literal["healthy", "degraded", "unavailable"]


class HealthCache(Protocol):
    async def get(self, organization_id: UUID, record_id: UUID) -> Health | None: ...
    async def put(self, organization_id: UUID, record_id: UUID, status: Health) -> None: ...


class RedisHealthCache:
    def __init__(self, client: Redis, ttl: int):
        self.client = client
        self.ttl = ttl

    @staticmethod
    def key(organization_id: UUID, record_id: UUID) -> str:
        return f"sentinel:v1:{organization_id}:health:{record_id}"

    async def get(self, organization_id: UUID, record_id: UUID) -> Health | None:
        value = await self.client.get(self.key(organization_id, record_id))
        return value if value in ("healthy", "degraded", "unavailable") else None

    async def put(self, organization_id: UUID, record_id: UUID, status: Health) -> None:
        if status not in ("healthy", "degraded", "unavailable"):
            raise ValueError("Unknown health status")
        await self.client.set(self.key(organization_id, record_id), status, ex=self.ttl)


async def read_health(repo: OrganizationRepository, record_id: UUID, cache: HealthCache | None) -> str | None:
    """Read immutable health observations, falling back to PostgreSQL on cache failure."""
    if cache is not None:
        try:
            cached = await cache.get(repo.organization_id, record_id)
            if cached is not None:
                return cached
        except RedisError:
            pass
    record = await repo.get(ServiceHealth, record_id)
    if record is None:
        return None
    if cache is not None and record.status in ("healthy", "degraded", "unavailable"):
        try:
            await cache.put(repo.organization_id, record_id, record.status)
        except RedisError:
            pass
    return record.status
