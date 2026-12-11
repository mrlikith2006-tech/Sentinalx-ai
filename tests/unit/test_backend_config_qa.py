"""QA tests for backend configuration validation (Phase 1, Codex Astra).

Covers Settings/env handling edge cases not exercised by the owner suite:
scheme validators, bounds, secret hygiene and immutability.
"""

from __future__ import annotations

import pytest
from pydantic import SecretStr, ValidationError

from backend.config import Settings
from backend.llm_providers.base import ProviderConfig

pytestmark = [pytest.mark.unit]

PG_URL = "postgresql+asyncpg://user:pw@127.0.0.1:5432/sentinel"


class TestSettingsValidation:
    def test_defaults_are_safe(self) -> None:
        settings = Settings()
        assert settings.environment == "development"
        assert settings.database_url is None and settings.redis_url is None
        assert settings.dashboard_token is None
        assert settings.pool_size == 5 and settings.requests_per_minute == 60

    @pytest.mark.parametrize("env", ["development", "testing", "production"])
    def test_environment_literal(self, env: str) -> None:
        assert Settings(environment=env).environment == env  # type: ignore[arg-type]

    @pytest.mark.parametrize("env", ["prod", "test", "", "PRODUCTION", " staging "])
    def test_environment_rejects_unknown(self, env: str) -> None:
        with pytest.raises(ValidationError):
            Settings(environment=env)  # type: ignore[arg-type]

    def test_database_url_requires_asyncpg(self) -> None:
        with pytest.raises(ValidationError):
            Settings(database_url=SecretStr("postgresql://user:pw@localhost/db"))
        with pytest.raises(ValidationError):
            Settings(database_url=SecretStr("sqlite+aiosqlite:///./x.db"))
        assert Settings(database_url=SecretStr(PG_URL)).database_url is not None

    @pytest.mark.parametrize(
        "url",
        ["http://localhost:6379", "rediss://", "unix:///tmp/redis.sock", "valkey://h:1"],
    )
    def test_redis_url_scheme_validation(self, url: str) -> None:
        if url in ("rediss://", "unix:///tmp/redis.sock"):
            assert Settings(redis_url=SecretStr(url)).redis_url is not None
        else:
            with pytest.raises(ValidationError):
                Settings(redis_url=SecretStr(url))

    @pytest.mark.parametrize(
        "field,value",
        [
            ("pool_size", 0), ("pool_size", 101), ("pool_size", -1),
            ("cache_ttl_seconds", 0), ("cache_ttl_seconds", 3601),
            ("metric_retention_days", 0), ("metric_retention_days", 3651),
            ("requests_per_minute", 0), ("requests_per_minute", 100001),
        ],
    )
    def test_numeric_bounds(self, field: str, value: int) -> None:
        with pytest.raises(ValidationError):
            Settings(**{field: value})

    def test_dashboard_token_min_length(self) -> None:
        with pytest.raises(ValidationError):
            Settings(dashboard_token=SecretStr("short"))
        assert Settings(dashboard_token=SecretStr("x" * 16)).dashboard_token is not None

    def test_extra_fields_forbidden(self) -> None:
        with pytest.raises(ValidationError):
            Settings(environment="testing", unexpected="value")  # type: ignore[call-arg]

    def test_settings_are_frozen(self) -> None:
        settings = Settings()
        with pytest.raises(ValidationError):
            settings.environment = "production"  # type: ignore[misc]

    def test_provider_config_bounds(self) -> None:
        with pytest.raises(ValidationError):
            ProviderConfig(timeout_seconds=0)
        with pytest.raises(ValidationError):
            ProviderConfig(retries=3)
        with pytest.raises(ValidationError):
            ProviderConfig(failure_threshold=0)
        assert ProviderConfig(timeout_seconds=120, retries=2).timeout_seconds == 120

    def test_secret_values_not_in_error_output(self) -> None:
        secret = "postgresql://user:SUPERSECRET@localhost/db"
        with pytest.raises(ValidationError) as exc:
            Settings(database_url=SecretStr(secret))
        assert "SUPERSECRET" not in str(exc.value)


class TestSettingsFromEnv:
    def test_env_prefix_mapping(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("SENTINEL_ENVIRONMENT", "testing")
        monkeypatch.setenv("SENTINEL_REQUESTS_PER_MINUTE", "7")
        monkeypatch.setenv("SENTINEL_POOL_SIZE", "3")
        settings = Settings.from_env()
        assert settings.environment == "testing"
        assert settings.requests_per_minute == 7
        assert settings.pool_size == 3

    def test_unprefixed_vars_ignored(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("SENTINEL_ENVIRONMENT", raising=False)
        monkeypatch.setenv("ENVIRONMENT", "production")
        monkeypatch.setenv("REQUESTS_PER_MINUTE", "1")
        assert Settings.from_env().environment == "development"

    def test_local_provider_json(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("SENTINEL_LOCAL_PROVIDER", '{"timeout_seconds": 5, "retries": 1}')
        settings = Settings.from_env()
        assert settings.local_provider.timeout_seconds == 5
        assert settings.local_provider.retries == 1

    def test_local_provider_invalid_json_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("SENTINEL_LOCAL_PROVIDER", "not-json")
        with pytest.raises(ValueError):
            Settings.from_env()

    def test_invalid_env_value_fails_closed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("SENTINEL_ENVIRONMENT", "production")
        monkeypatch.setenv("SENTINEL_DATABASE_URL", "mysql://localhost/db")
        with pytest.raises(ValidationError):
            Settings.from_env()
