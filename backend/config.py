import os
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from backend.llm_providers.base import ProviderConfig


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)
    environment: Literal["development", "testing", "production"] = "development"
    local_provider: ProviderConfig = Field(default_factory=ProviderConfig)
    database_url: SecretStr | None = None
    redis_url: SecretStr | None = None
    pool_size: int = Field(default=5, ge=1, le=100)
    cache_ttl_seconds: int = Field(default=60, ge=1, le=3600)
    metric_retention_days: int = Field(default=90, ge=1, le=3650)
    requests_per_minute: int = Field(default=60, ge=1, le=100000)
    dashboard_token: SecretStr | None = Field(default=None, min_length=16)
    dashboard_organization_id: UUID = UUID("00000000-0000-4000-8000-000000000001")

    @field_validator("database_url")
    @classmethod
    def postgres_driver(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not value.get_secret_value().startswith("postgresql+asyncpg://"):
            raise ValueError("Database URL requires the PostgreSQL asyncpg driver")
        return value

    @field_validator("redis_url")
    @classmethod
    def redis_scheme(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not value.get_secret_value().startswith(("redis://", "rediss://", "unix://")):
            raise ValueError("Redis URL requires a supported Redis transport")
        return value

    @classmethod
    def from_env(cls) -> "Settings":
        values: dict[str, object] = {name: os.environ[key] for name in cls.model_fields
                  if (key := "SENTINEL_" + name.upper()) in os.environ}
        if "local_provider" in values:
            values["local_provider"] = ProviderConfig.model_validate_json(os.environ["SENTINEL_LOCAL_PROVIDER"])
        return cls.model_validate(values)
