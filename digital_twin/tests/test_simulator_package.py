"""Smoke tests for the reconstructed simulator package.

The package was untracked, partially broken legacy code; these tests pin
the repaired import surface and deny-by-default isolation semantics.
They do NOT claim engine correctness — SimPyEngine/PurePythonEngine
behavior remains covered only by its own (absent) suite.
"""
import pytest


def test_package_imports_and_exports():
    import digital_twin.simulator as sim
    assert "PurePythonEngine" in sim.__all__
    assert "VirtualEnterprise" in sim.__all__
    assert "IsolationPolicy" not in sim.__all__  # not re-exported today


def test_isolation_policy_deny_by_default():
    from digital_twin.simulator.environment_manager import IsolationPolicy
    p = IsolationPolicy()
    assert p.allow_outbound_network is False
    assert p.privileged_container is False
    assert p.read_only_filesystem is True
    assert p.run_as_non_root is True
    assert p.drop_capabilities == ("ALL",)
    assert "/proc" in p.prohibited_paths
    assert p.require_audit_log is True


def test_resource_limits_from_policy():
    from digital_twin.simulator.environment_manager import (
        IsolationPolicy,
        ResourceLimits,
    )
    p = IsolationPolicy(memory_limit_mb=1024, cpu_limit_percent=25.0)
    r = ResourceLimits.from_policy(p)
    assert r.memory_limit_bytes == 1024 * 1024 * 1024
    assert r.cpu_quota == 25000
    assert r.max_concurrent == p.max_concurrent_simulations


def test_policy_bounds_enforced():
    from pydantic import ValidationError

    from digital_twin.simulator.environment_manager import IsolationPolicy
    with pytest.raises(ValidationError):
        IsolationPolicy(memory_limit_mb=10)      # below ge=64
    with pytest.raises(ValidationError):
        IsolationPolicy(environment_size="huge")  # bad pattern
    with pytest.raises(ValidationError):
        IsolationPolicy(privileged_container="yes")  # strict type


def test_virtual_enterprise_fictional_only():
    from digital_twin.simulator.virtual_enterprise import (
        OrganizationSize,
        VirtualEnterprise,
    )
    e = VirtualEnterprise(name="Acme Synthetic", size=OrganizationSize.SMALL,
                          seed=42)
    assert e.counts()["organizations"] == 0
    assert e.validate_fictional() == []


def test_engine_classes_importable():
    from digital_twin.simulator.simulation_engine import PurePythonEngine
    from digital_twin.simulator.types import SimulationEngine
    assert issubclass(PurePythonEngine, SimulationEngine)
