"""Offline owner-to-owner handoffs. These records do not create HTTP endpoints."""
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ModelReview(Record):
    organization_id: UUID
    candidate_ref: UUID
    evaluation_ref: UUID


class MediaReview(Record):
    organization_id: UUID
    asset_ref: UUID
    modality: Literal["image", "audio", "video", "document"]


class TestPlan(Record):
    contract_version: Literal["1.0.0"]
    suite: Literal["unit", "contracts", "database", "integration", "frontend"]
    fixture_ref: UUID


class TestEvidence(Record):
    suite: Literal["unit", "contracts", "database", "integration", "frontend"]
    outcome: Literal["passed", "failed", "skipped"]
    evidence_ref: UUID
    completed_at: AwareDatetime


class CompatibilityProbe(Record):
    service: Literal["security", "ml", "knowledge", "twin", "frontend", "backend"]
    contract_version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    evidence_ref: UUID


class CompatibilityResult(Record):
    service: Literal["security", "ml", "knowledge", "twin", "frontend", "backend"]
    state: Literal["compatible", "incompatible", "unavailable", "mock_only"]
    evidence_ref: UUID
