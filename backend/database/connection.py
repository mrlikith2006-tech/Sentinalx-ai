import asyncio
from contextlib import asynccontextmanager
from typing import AsyncIterator
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from backend.database.repository import OrganizationRepository


class Database:
    def __init__(self, url: str, pool_size: int):
        self.engine = create_async_engine(url, pool_size=pool_size, max_overflow=0,
                                          pool_timeout=3, pool_pre_ping=True, hide_parameters=True,
                                          connect_args={"timeout": 4, "server_settings": {"timezone": "0"}})
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    @asynccontextmanager
    async def transaction(self, organization_id: UUID) -> AsyncIterator[OrganizationRepository]:
        async with self.sessions.begin() as session:
            await session.execute(text("SELECT set_config('sentinel.organization_id', :id, true)"),
                                  {"id": str(organization_id)})
            yield OrganizationRepository(session, organization_id)

    async def healthy(self) -> bool:
        try:
            async with asyncio.timeout(4), self.engine.connect() as connection:
                return await connection.scalar(text("SELECT version_num FROM alembic_version")) == "0002"
        except Exception:
            return False

