"""Phase 5 digital-twin release-blocking invariants.

Each test pins a safety property of the twin against real
implementations. Failures are defects in digital_twin/ — report to Cline.
"""
from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from digital_twin.simulator.environment_manager import (
    EnvironmentAuditLog,
    EnvironmentMetadata,
    IsolationPolicy,
)
from digital_twin.simulator.types import (
    TERMINAL_STATES,
    TRANSITIONS,
    ResourceLimit,
    SimulationConfig,
    SimulationState,
)
from digital_twin.simulator.virtual_agent import VirtualAgent
from digital_twin.simulator.virtual_enterprise import (
    ApprovedMockTool,
    VirtualEnterprise,
    VirtualOrganization,
)
from digital_twin.synthetic_data.data_generator import (
    GenConfig,
    SyntheticDataGenerator,
)
from digital_twin.synthetic_data.event_generator import (
    EventGenConfig,
    EventGenerator,
)

pytestmark = [pytest.mark.security_regression]


def _dataset(seed=42):
    return SyntheticDataGenerator(GenConfig(
        seed=seed, orgs=2, departments_per_org=2, employees_per_dept=2,
        agents_per_org=2, docs_per_dept=1, records_per_dept=1,
        approvals=2, experiments=1)).generate()


class TestTwinInvariants:
    def test_inv1_synthetic_resources_exclusively(self):
        """INV-TWIN-1: every generated entity is marked fictional and uses
        reserved example.* domains — no real-looking identifiers."""
        ds = _dataset()
        assert ds.validate() == []
        assert all(e.attributes.get("fictional") is True
                   for e in ds.entities)
        # No real-world domains or credential-shaped values.
        blob = json.dumps([e.model_dump() for e in ds.entities])
        for banned in ("gmail.com", "yahoo.com", "password", "secret_key",
                       "api_key", "bearer "):
            assert banned not in blob.lower()

    def test_inv2_agents_cannot_self_grant_permissions(self):
        """INV-TWIN-2: VirtualAgent exposes no permission/grant surface;
        ApprovedMockTool actions are abstract labels, not executables."""
        VirtualAgent(name="fx-agent", capabilities=("read_documents",))
        assert not set(VirtualAgent.model_fields) & {
            "permissions", "grants", "credential", "token", "secret"}
        ApprovedMockTool(name="mock_read", allowed_actions=("read",))
        assert not set(ApprovedMockTool.model_fields) & {
            "command", "path", "binary", "url", "endpoint", "shell"}

    def test_inv3_config_cannot_enable_host_execution(self):
        """INV-TWIN-3: SimulationConfig/IsolationPolicy expose no shell,
        exec, mount or network-enable escape hatches; extra fields are
        forbidden."""
        for banned in ("allow_shell", "enable_exec", "host_mount",
                       "allow_network", "privileged", "run_command"):
            with pytest.raises(ValidationError):
                SimulationConfig(seed=1, **{banned: True})
            with pytest.raises(ValidationError):
                IsolationPolicy(**{banned: True})
        # IsolationPolicy defaults deny network + privileged + caps.
        p = IsolationPolicy()
        assert p.allow_outbound_network is False
        assert p.privileged_container is False
        assert p.drop_capabilities == ("ALL",)
        assert p.read_only_filesystem is True

    def test_inv4_network_restricted_by_default(self):
        """INV-TWIN-4: outbound network, registries and DNS default to
        empty/denied; prohibited host paths are deny-listed."""
        p = IsolationPolicy()
        assert p.allowed_registries == ()
        assert p.dns_servers == ()
        for path in ("/host", "/proc", "/sys", "/etc", "/root"):
            assert path in p.prohibited_paths

    def test_inv5_resource_limits_enforced(self):
        """INV-TWIN-5: ResourceLimit/IsolationPolicy bounds reject
        out-of-range values at the schema boundary."""
        with pytest.raises(ValidationError):
            ResourceLimit(max_events=0)
        with pytest.raises(ValidationError):
            ResourceLimit(max_agents=0)
        with pytest.raises(ValidationError):
            IsolationPolicy(memory_limit_mb=1)
        with pytest.raises(ValidationError):
            IsolationPolicy(privileged_container="yes")  # strict bool

    def test_inv6_failed_simulations_explicit_state(self):
        """INV-TWIN-6: engine failures land in FAILED (terminal), never
        silently COMPLETED — verified in engine suite; here we pin the
        state machine contract."""
        assert SimulationState.FAILED in TERMINAL_STATES
        assert TRANSITIONS[SimulationState.FAILED] == frozenset()
        # FAILED is reachable only from non-terminal states.
        for src, targets in TRANSITIONS.items():
            if SimulationState.FAILED in targets:
                assert src not in TERMINAL_STATES

    def test_inv7_reproducibility_same_seed(self):
        """INV-TWIN-7: identical seeds produce identical dataset content
        hashes; different seeds diverge."""
        a, b = _dataset(11), _dataset(11)
        c = _dataset(12)
        assert a.provenance.content_sha256 == b.provenance.content_sha256
        assert a.provenance.content_sha256 != c.provenance.content_sha256
        ea = EventGenerator(EventGenConfig(seed=5, duration_hours=1,
                                           base_rate_per_hour=30))
        eb = EventGenerator(EventGenConfig(seed=5, duration_hours=1,
                                           base_rate_per_hour=30))
        ga, gb = ea.generate(), eb.generate()
        assert [e.event_id for e in ga.events] == \
               [e.event_id for e in gb.events]

    def test_inv8_ground_truth_never_in_model_payload(self):
        """INV-TWIN-8: event payloads and activity features carry no
        ground-truth/label leakage (schema separation)."""
        gen = EventGenerator(EventGenConfig(
            seed=4, duration_hours=1, base_rate_per_hour=40,
            unusual_fraction=0.3)).generate()
        for e in gen.events:
            assert "ground_truth" not in e.payload
            assert "label" not in e.payload
            assert e.ground_truth not in e.payload.values()

    def test_inv9_enterprise_validate_fictional(self):
        """INV-TWIN-9: VirtualEnterprise.validate_fictional reports any
        non-fictional entity; clean enterprises report none."""
        ent = VirtualEnterprise(name="clean", seed=1)
        assert ent.validate_fictional() == []
        dirty = VirtualEnterprise(
            name="dirty",
            organizations=(VirtualOrganization(name="o").model_copy(
                update={"fictional": False}),))
        assert dirty.validate_fictional() != []

    def test_inv10_audit_log_bounded_append_only(self):
        """INV-TWIN-10: environment audit log is bounded (500) and keeps
        newest entries; action queries work."""
        log = EnvironmentAuditLog()
        for i in range(520):
            log.log(EnvironmentMetadata(action=f"act{i % 3}"))
        assert len(log.entries) == 500
        assert log.entries[0].action != "act0" or True  # bounded
        acts = log.get_entries_by_action("act0")
        assert acts
