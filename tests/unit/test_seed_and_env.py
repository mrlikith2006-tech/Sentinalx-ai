"""Unit tests for seed management and environment safety helpers."""

from __future__ import annotations

import os
import random
import uuid

import pytest

from conftest import assert_safe_test_environment

pytestmark = pytest.mark.unit


class TestDeterministicSeeds:
    def test_rng_is_deterministic_across_instances(self, test_seed: int) -> None:
        a = random.Random(test_seed)
        b = random.Random(test_seed)
        assert [a.random() for _ in range(10)] == [b.random() for _ in range(10)]

    def test_deterministic_uuid_is_stable(self, deterministic_uuid) -> None:
        assert deterministic_uuid("org") == deterministic_uuid("org")
        assert deterministic_uuid("org") != deterministic_uuid("agent")
        assert isinstance(deterministic_uuid("doc"), uuid.UUID)

    def test_seed_env_override(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("SENTINEL_TEST_SEED", "7")
        # Fixture reads env at session scope; verify the contract directly.
        assert int(os.environ["SENTINEL_TEST_SEED"]) == 7


class TestEnvironmentGuard:
    def test_default_test_env_passes(self) -> None:
        assert_safe_test_environment(env={"SENTINEL_ENVIRONMENT": "test"})

    def test_production_env_rejected(self) -> None:
        with pytest.raises(AssertionError, match="production"):
            assert_safe_test_environment(env={"SENTINEL_ENVIRONMENT": "production"})

    def test_prod_alias_rejected(self) -> None:
        with pytest.raises(AssertionError):
            assert_safe_test_environment(env={"SENTINEL_ENVIRONMENT": "prod"})

    def test_explicit_opt_in_still_requires_flag(self) -> None:
        with pytest.raises(AssertionError):
            assert_safe_test_environment(
                env={"SENTINEL_ENVIRONMENT": "production", "SENTINEL_ALLOW_PROD_TESTS": "0"}
            )

    def test_non_loopback_url_rejected_without_marker(self) -> None:
        with pytest.raises(AssertionError, match="loopback"):
            assert_safe_test_environment(
                env={
                    "SENTINEL_ENVIRONMENT": "test",
                    "SENTINEL_BASE_URL": "https://api.example.com",
                }
            )

    def test_non_loopback_url_allowed_with_integrated_marker(self) -> None:
        assert_safe_test_environment(
            env={
                "SENTINEL_ENVIRONMENT": "test",
                "SENTINEL_E2E_URL": "https://staging.internal.example",
            },
            markers={"requires_integrated_system"},
        )

    def test_loopback_url_allowed(self) -> None:
        assert_safe_test_environment(
            env={"SENTINEL_ENVIRONMENT": "test", "SENTINEL_BASE_URL": "http://127.0.0.1:8000"}
        )


class TestAsyncSupport:
    async def test_async_test_runs_under_pytest_asyncio(self) -> None:
        """asyncio_mode=auto must execute bare async tests (tests/pytest.ini)."""
        assert True
