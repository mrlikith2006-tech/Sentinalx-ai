"""QA tests for organization-scoped repository invariants and pure REST
helpers (Phase 1). DB sessions are mocked — no PostgreSQL required; the
owner suite covers the live cluster path."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from backend.core.exceptions import ApiError, public_adapter_error
from backend.database.models import ServiceHealth
from backend.database.repository import OrganizationRepository
from backend.rest_api import local_page, page

pytestmark = [pytest.mark.unit]


def repo() -> tuple[OrganizationRepository, Mock]:
    session = Mock()
    session.add = Mock()
    session.flush = AsyncMock()
    session.scalar = AsyncMock(return_value=None)
    session.scalars = AsyncMock(return_value=[])
    session.execute = AsyncMock()
    org = uuid4()
    return OrganizationRepository(session, org), session  # type: ignore[arg-type]


class TestOrganizationRepository:
    async def test_insert_rejects_foreign_organization(self) -> None:
        repository, session = repo()
        foreign = ServiceHealth(organization_id=uuid4(), service="x", status="healthy")
        with pytest.raises(ValueError, match="mismatch"):
            await repository.insert(foreign)
        session.add.assert_not_called()

    async def test_insert_scopes_row_to_repository_org(self) -> None:
        repository, session = repo()
        row = ServiceHealth(service="gateway", status="healthy")
        result = await repository.insert(row)
        assert result.organization_id == repository.organization_id
        session.add.assert_called_once_with(row)
        session.flush.assert_awaited_once()

    async def test_get_and_recent_are_org_scoped(self) -> None:
        repository, session = repo()
        record_id = uuid4()
        await repository.get(ServiceHealth, record_id)
        await repository.recent(ServiceHealth, limit=10)
        # Both went through the mocked session — scoping is enforced by the
        # WHERE clause built from self.organization_id (verified in owner PG tests).
        session.scalar.assert_awaited()
        session.scalars.assert_awaited()

    @pytest.mark.parametrize("limit", [0, -1, 201])
    async def test_recent_limit_bounds(self, limit: int) -> None:
        repository, _ = repo()
        with pytest.raises(ValueError, match="Limit"):
            await repository.recent(ServiceHealth, limit=limit)

    async def test_expire_metrics_validates_retention(self) -> None:
        repository, _ = repo()
        with pytest.raises(ValueError, match="Retention"):
            await repository.expire_metrics(0)

    async def test_expire_metrics_deletes_both_metric_models(self) -> None:
        repository, session = repo()
        await repository.expire_metrics(90)
        assert session.execute.await_count == 2  # ServiceHealth + BenchmarkResult


class TestRestPagination:
    def test_page_bounds(self) -> None:
        from backend.contracts.rest import ListQuery

        rows = [{"n": i} for i in range(5)]
        # page() trusts the caller's slice and applies limit + has_more.
        result = page(rows[1:], ListQuery(limit=2, offset=1))
        assert result.items == rows[1:3]
        assert result.has_more is True
        assert result.offset == 1 and result.limit == 2
        tail = page(rows, ListQuery(limit=10))
        assert tail.has_more is False and len(tail.items) == 5

    def test_local_page_filters_sorts_and_paginates(self) -> None:
        from backend.contracts.rest import ListQuery

        rows = [
            {"id": "b", "t": datetime(2026, 1, 2, tzinfo=UTC)},
            {"id": "a", "t": datetime(2026, 1, 1, tzinfo=UTC)},
            {"id": "c", "t": datetime(2026, 1, 3, tzinfo=UTC)},
        ]
        query = ListQuery(limit=2, sort="created_at")
        result = local_page(rows, query,
                            identifier=lambda r: r["id"],
                            timestamp=lambda r: r["t"])
        # ascending sort by (timestamp, id): a, b, c → first two a,b
        assert [i["id"] for i in result.items] == ["a", "b"]
        assert result.has_more is True
        desc = local_page(rows, ListQuery(limit=1, sort="-created_at"),
                          identifier=lambda r: r["id"],
                          timestamp=lambda r: r["t"])
        assert desc.items[0]["id"] == "c"
        since = local_page(rows, ListQuery(since=datetime(2026, 1, 2, 12, tzinfo=UTC)),
                           identifier=lambda r: r["id"],
                           timestamp=lambda r: r["t"])
        assert [i["id"] for i in since.items] == ["c"]


class TestPublicErrorMapping:
    @pytest.mark.parametrize(
        "status,code",
        [(401, "unauthenticated"), (403, "authorization_denied"),
         (404, "dependency_unavailable"), (500, "dependency_unavailable"),
         (422, "dependency_unavailable")],
    )
    def test_adapter_errors_fail_closed(self, status: int, code: str) -> None:
        mapped = public_adapter_error(ApiError(status, "internal_detail", "secret detail"))
        assert mapped.status == (status if status in (401, 403) else 503)
        assert mapped.code == code
        assert "secret" not in mapped.message

    def test_api_error_attributes(self) -> None:
        exc = ApiError(429, "rate_limited", "slow down")
        assert exc.status == 429 and exc.code == "rate_limited"
        assert str(exc) == "slow down"
