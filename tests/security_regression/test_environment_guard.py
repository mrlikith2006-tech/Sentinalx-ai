"""Security regression: the suite must refuse production-looking targets.

Exercises the autouse guard helper directly. These tests prove the
framework fails closed — they are defensive checks, not attack tooling.
"""

from __future__ import annotations

import pytest

from conftest import assert_safe_test_environment

pytestmark = [pytest.mark.security, pytest.mark.unit]


class TestProductionGuard:
    def test_production_environment_fails_closed(self) -> None:
        with pytest.raises(AssertionError):
            assert_safe_test_environment(env={"SENTINEL_ENVIRONMENT": "production"})

    def test_remote_base_url_fails_closed(self) -> None:
        with pytest.raises(AssertionError):
            assert_safe_test_environment(
                env={
                    "SENTINEL_ENVIRONMENT": "test",
                    "SENTINEL_BASE_URL": "https://sentinelai-x.example.com",
                }
            )

    def test_loopback_stack_passes(self) -> None:
        assert_safe_test_environment(
            env={
                "SENTINEL_ENVIRONMENT": "test",
                "SENTINEL_BASE_URL": "http://localhost:8000",
                "DATABASE_URL": "postgresql://u:p@localhost:5432/test",
            }
        )
