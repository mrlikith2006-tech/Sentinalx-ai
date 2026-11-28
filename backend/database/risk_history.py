from uuid import UUID

from backend.core.risk_engine import Assessment
from backend.database.connection import Database
from backend.database.models import AggregateRiskRecord


class PostgresRiskHistory:
    def __init__(self, database: Database):
        self.database = database

    async def append(self, assessment: Assessment) -> None:
        async with self.database.transaction(assessment.context.organization_id) as repo:
            await repo.insert(AggregateRiskRecord(id=assessment.assessment_id,
                created_at=assessment.assessed_at, report=assessment.model_dump(mode="json")))

    async def get(self, organization_id: UUID, assessment_id: UUID) -> Assessment | None:
        import json
        async with self.database.transaction(organization_id) as repo:
            row = await repo.get(AggregateRiskRecord, assessment_id)
            return Assessment.model_validate_json(json.dumps(row.report)) if row else None
