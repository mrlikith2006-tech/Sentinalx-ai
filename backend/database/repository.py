from datetime import datetime, timedelta, timezone
from typing import TypeVar
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.models import BenchmarkResult, ScopedRecord, ServiceHealth

R = TypeVar("R", bound=ScopedRecord)


class OrganizationRepository:
    def __init__(self, session: AsyncSession, organization_id: UUID):
        self._session = session
        self.organization_id = organization_id

    async def insert(self, row: R) -> R:
        if row.organization_id not in (None, self.organization_id):
            raise ValueError("Organization mismatch")
        row.organization_id = self.organization_id
        self._session.add(row)
        await self._session.flush()
        return row

    async def get(self, model: type[R], record_id: UUID) -> R | None:
        return await self._session.scalar(select(model).where(
            model.organization_id == self.organization_id, model.id == record_id))

    async def recent(self, model: type[R], limit: int = 50) -> list[R]:
        if not 1 <= limit <= 200:
            raise ValueError("Limit must be between 1 and 200")
        query = select(model).where(model.organization_id == self.organization_id)
        return list(await self._session.scalars(query.order_by(
            model.created_at.desc(), model.id.desc()).limit(limit)))

    async def expire_metrics(self, retention_days: int) -> None:
        if retention_days < 1:
            raise ValueError("Retention must be positive")
        cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
        for model in (ServiceHealth, BenchmarkResult):
            await self._session.execute(delete(model).where(
                model.organization_id == self.organization_id, model.created_at < cutoff))
