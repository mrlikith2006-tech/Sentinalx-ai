import os
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    environment: Literal["development", "testing", "production"] = "development"
    database_url: SecretStr | None = None
    redis_url: SecretStr | None = None
    pool_size: int = Field(default=5, ge=1, le=100)
    cache_ttl_seconds: int = Field(default=60, ge=1, le=3600)
    metric_retention_days: int = Field(default=90, ge=1, le=3650)
    requests_per_minute: int = Field(default=60, ge=1, le=100000)
    dashboard_token: SecretStr | None = Field(default=None, min_length=16)

    @classmethod
    def from_env(cls) -> "Settings":
        values = {name: os.environ[key] for name in cls.model_fields
                  if (key := "SENTINEL_" + name.upper()) in os.environ}
        return cls.model_validate(values)
