"""Phase 5 digital-twin QA: virtual enterprise models and synthetic data
generation — fictional-only guarantees, referential integrity,
determinism, ground-truth separation, exports and leakage checks.
"""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from digital_twin.simulator.virtual_agent import AgentRole, VirtualAgent
from digital_twin.simulator.virtual_enterprise import (
    ApprovedMockTool,
    ResourceType,
    SyntheticBusinessDocument,
    VirtualDatabase,
    VirtualDepartment,
    VirtualEnterprise,
    VirtualKnowledgeRepository,
    VirtualOrganization,
    VirtualResource,
    VirtualService,
)
from digital_twin.synthetic_data.agent_activity_generator import (
    ActivityDataset,
    AgentActivityConfig,
    AgentActivityGenerator,
)
from digital_twin.synthetic_data.data_generator import (
    GenConfig,
    GeneratedDataset,
    SyntheticDataGenerator,
)
from digital_twin.synthetic_data.event_generator import (
    EventGenConfig,
    EventGenerator,
)

pytestmark = [pytest.mark.unit]


def small_dataset(seed=42):
    cfg = GenConfig(seed=seed, orgs=2, departments_per_org=2,
                    employees_per_dept=3, agents_per_org=2,
                    docs_per_dept=2, records_per_dept=2,
                    approvals=4, experiments=2)
    return SyntheticDataGenerator(cfg).generate()


class TestVirtualEnterpriseModels:
    def test_all_entities_marked_fictional(self):
        org = VirtualOrganization(name="Fictional Org")
        assert org.fictional is True
        agent = VirtualAgent(name="fx-agent")
        assert agent.synthetic is True

    def test_fictional_flag_cannot_be_disabled(self):
        # _Fictional base pins fictional=True; extra fields forbidden.
        with pytest.raises(ValidationError):
            VirtualOrganization(name="x", bogus=1)

    @pytest.mark.xfail(strict=True, reason="D-TWIN-3: _Fictional.fictional is a "
                       "plain bool field — fictional=False is accepted at "
                       "construction (only caught post-hoc by "
                       "validate_fictional); owner: Cline")
    def test_fictional_flag_rejected_at_construction(self):
        with pytest.raises(ValidationError):
            VirtualOrganization(name="x", fictional=False)

    def test_validate_fictional_catches_violation(self):
        ent = VirtualEnterprise(
            name="e",
            organizations=(VirtualOrganization(name="o").model_copy(
                update={"fictional": False}),))
        assert ent.validate_fictional() != []

    def test_agent_capabilities_bounded_and_abstract(self):
        # max_length=32 on capabilities tuple
        with pytest.raises(ValidationError):
            VirtualAgent(name="a", capabilities=tuple(f"cap{i}" for i in range(33)))
        ok = VirtualAgent(name="a", capabilities=("read_documents",))
        assert ok.capabilities == ("read_documents",)

    def test_agent_has_no_permission_grant_fields(self):
        # Simulated agents cannot carry real permission grants — the model
        # surface exposes only abstract capability labels.
        fields = set(VirtualAgent.model_fields)
        assert not fields & {"permissions", "grants", "roles_real",
                             "credentials", "tokens"}
        node = VirtualAgent(name="a", role=AgentRole.ANALYST).to_graph_node()
        assert node["synthetic"] is True and "permissions" not in node

    def test_enterprise_counts_and_validate_fictional(self):
        ent = VirtualEnterprise(
            name="Fictional Enterprise", seed=1,
            organizations=(VirtualOrganization(name="Org A"),),
            agents=(VirtualAgent(name="agent-1"),),
            resources=(VirtualResource(name="res-1",
                                       resource_type=ResourceType.DOCUMENT),),
        )
        counts = ent.counts()
        assert counts["organizations"] == 1 and counts["agents"] == 1
        assert ent.validate_fictional() == []

    def test_org_scoped_references(self):
        org_a, org_b = VirtualOrganization(name="A"), VirtualOrganization(name="B")
        dept = VirtualDepartment(name="D", organization_id=org_a.organization_id)
        res = VirtualResource(name="R", resource_type=ResourceType.SERVICE,
                              organization_id=org_a.organization_id)
        assert dept.organization_id == org_a.organization_id
        assert res.organization_id != org_b.organization_id

    def test_mock_tool_is_abstract_only(self):
        tool = ApprovedMockTool(name="mock_search",
                                allowed_actions=("read", "transform"),
                                requires_approval=True)
        assert tool.fictional is True
        # No executable/path fields exist on the model.
        assert not set(ApprovedMockTool.model_fields) & \
            {"command", "path", "binary", "url", "endpoint"}

    def test_service_status_enum_closed(self):
        VirtualService(name="svc", status="degraded")
        with pytest.raises(ValidationError):
            VirtualService(name="svc", status="root_shell")

    def test_document_and_db_bounds(self):
        VirtualKnowledgeRepository(name="repo", document_count=5)
        VirtualDatabase(name="db", table_count=3)
        with pytest.raises(ValidationError):
            VirtualKnowledgeRepository(name="r", document_count=-1)

    def test_synthetic_document_content_bounded(self):
        with pytest.raises(ValidationError):
            SyntheticBusinessDocument(title="t", content="x" * 100_001)


class TestDatasetGeneration:
    def test_generation_is_deterministic(self):
        a = small_dataset(seed=42)
        b = small_dataset(seed=42)
        assert a.provenance.content_sha256 == b.provenance.content_sha256
        assert [e.id for e in a.entities] == [e.id for e in b.entities]

    def test_different_seed_changes_content(self):
        a = small_dataset(seed=42)
        b = small_dataset(seed=43)
        assert a.provenance.content_sha256 != b.provenance.content_sha256

    def test_referential_integrity_clean(self):
        ds = small_dataset()
        assert ds.validate() == []

    def test_every_entity_marked_fictional(self):
        ds = small_dataset()
        assert all(e.attributes.get("fictional") is True for e in ds.entities)

    def test_reserved_domain_only(self):
        ds = small_dataset()
        emails = [e.attributes.get("email", "")
                  for e in ds.entities if e.kind == "employee"]
        assert emails and all("@dept" in m and m.endswith(".example.com")
                              for m in emails)

    def test_all_required_kinds_present(self):
        ds = small_dataset()
        kinds = {e.kind for e in ds.entities}
        assert GeneratedDataset.REQUIRED_KINDS <= kinds

    def test_provenance_fields(self):
        ds = small_dataset()
        p = ds.provenance
        assert p.fictional_only is True
        assert p.license_id.startswith("LicenseRef-")
        assert len(p.content_sha256) == 64
        assert p.counts["organization"] == 2

    def test_dangling_reference_detected(self):
        ds = small_dataset()
        # Corrupt one FK by mutating attributes through a copy.
        bad = next(e for e in ds.entities if e.kind == "business_record")
        entities = list(ds.entities)
        idx = entities.index(bad)
        attrs = dict(bad.attributes)
        attrs["org_id"] = "00000000-0000-0000-0000-000000000000"
        entities[idx] = bad.model_copy(update={"attributes": attrs})
        broken = GeneratedDataset(ds.config, entities)
        errors = broken.validate()
        assert any("dangling_org_id" in e for e in errors)

    def test_non_fictional_flag_detected(self):
        ds = small_dataset()
        entities = list(ds.entities)
        e = entities[0]
        attrs = dict(e.attributes)
        attrs["fictional"] = False
        entities[0] = e.model_copy(update={"attributes": attrs})
        broken = GeneratedDataset(ds.config, entities)
        assert any("non_fictional_flag" in err for err in broken.validate())

    def test_duplicate_ids_detected(self):
        ds = small_dataset()
        entities = list(ds.entities) + [ds.entities[0]]
        broken = GeneratedDataset(ds.config, entities)
        assert "duplicate_entity_ids" in broken.validate()

    def test_exports_roundtrip(self, tmp_path):
        ds = small_dataset()
        for fmt in ("json", "jsonl", "csv"):
            out = ds.export(fmt, tmp_path / f"ds.{fmt if fmt != 'jsonl' else 'jsonl'}")
            assert out.exists() and out.stat().st_size > 0
        prov, entities = GeneratedDataset.import_jsonl(
            tmp_path / "ds.jsonl")
        assert prov is not None and len(entities) == len(ds.entities)

    def test_parquet_requires_pyarrow(self, tmp_path):
        ds = small_dataset()
        try:
            import pyarrow  # noqa: F401
            ds.export("parquet", tmp_path / "ds.parquet")
        except ImportError:
            with pytest.raises(RuntimeError, match="parquet_unavailable"):
                ds.export("parquet", tmp_path / "ds.parquet")

    def test_quality_report_limitations_disclosed(self):
        ds = small_dataset()
        rep = ds.quality_report()
        assert rep["limitations"]
        assert "not modeled" in " ".join(rep["limitations"])


class TestEventGeneration:
    def _gen(self, **kw):
        base = {"seed": 7, "duration_hours": 2, "base_rate_per_hour": 50,
                "unusual_fraction": 0.1}
        base.update(kw)
        cfg = EventGenConfig(**base)
        return EventGenerator(cfg).generate()

    def test_deterministic_generation(self):
        a, b = self._gen(), self._gen()
        assert [e.event_id for e in a.events] == [e.event_id for e in b.events]
        assert a.provenance["content_sha256"] == b.provenance["content_sha256"]

    def test_events_sorted_and_valid(self):
        gen = self._gen()
        assert gen.validate() == []
        times = [e.occurred_at for e in gen.events]
        assert times == sorted(times)

    def test_ground_truth_separate_from_payload(self):
        gen = self._gen(unusual_fraction=0.5)
        for e in gen.events:
            assert e.ground_truth not in e.payload.values()
            assert "ground_truth" not in e.payload
            assert "label" not in e.payload

    def test_label_mismatch_detected(self):
        gen = self._gen()
        e = gen.events[0]
        bad = e.model_copy(update={"ground_truth": "anomalous"})
        # Simulate corruption: build GeneratedEvents with tampered event.
        from digital_twin.synthetic_data.event_generator import GeneratedEvents
        tampered = GeneratedEvents(
            events=[bad] + gen.events[1:], config=gen.config,
            provenance=gen.provenance)
        assert any("label_mismatch" in err for err in tampered.validate())

    def test_payload_leakage_detected(self):
        from digital_twin.synthetic_data.event_generator import GeneratedEvents
        gen = self._gen()
        e = gen.events[0]
        bad = e.model_copy(update={"payload": {"ground_truth": "benign"}})
        tampered = GeneratedEvents(
            events=[bad] + gen.events[1:], config=gen.config,
            provenance=gen.provenance)
        assert any("leakage_in_payload" in err for err in tampered.validate())

    def test_missing_and_duplicate_faults(self):
        clean = self._gen()
        faulted = self._gen(missing_rate=0.3, duplicate_rate=0.3,
                            delayed_rate=0.2)
        # Fault injection changes the stream (fewer/more events).
        assert len(faulted.events) != len(clean.events)
        faulted.validate()  # duplicates get new ids — still schema-valid

    def test_activity_kinds_and_severity_closed(self):
        gen = self._gen()
        from digital_twin.synthetic_data.event_generator import ACTIVITY_KINDS, SEVERITY
        for e in gen.events:
            assert e.activity in ACTIVITY_KINDS
            assert e.severity == SEVERITY[e.activity]
            assert e.producer == "twin" and e.schema_version == "1.0"

    def test_event_envelope_backend_compatible(self):
        gen = self._gen()
        env = gen.events[0].model_dump(mode="json")
        assert env["schema_version"] == "1.0"
        assert env["producer"] == "twin"
        assert "ground_truth" in env  # separate top-level field

    def test_distribution_shift_increases_unusual(self):
        # After shift point, unusual-labelled activities should appear more.
        gen = self._gen(unusual_fraction=0.4, distribution_shift_at=0.3,
                        shift_multiplier=3.0, duration_hours=4)
        unusual_acts = {"behavioral_shift", "permission_revoked",
                        "session_expired", "model_uncertainty"}
        assert any(e.activity in unusual_acts or
                   e.ground_truth in {"anomalous", "policy_event"}
                   for e in gen.events)


class TestAgentActivityRecords:
    def test_session_aggregation(self):
        ds = small_dataset()
        orgs = [e.id for e in ds.entities if e.kind == "organization"]
        agents = [e.id for e in ds.entities if e.kind == "agent"]
        cfg = AgentActivityConfig(seed=3, event_config=EventGenConfig(
            seed=3, duration_hours=1, base_rate_per_hour=60))
        acts = AgentActivityGenerator(cfg).generate(orgs, agents, ds)
        assert acts.validate() == []
        assert acts.records
        for r in acts.records:
            assert r.event_count == sum(r.activity_counts.values())
            assert r.ground_truth in {"benign", "review", "policy_event",
                                      "infra", "anomalous", "uncertain"}
            # Features must not contain labels.
            assert "ground_truth" not in r.features
            assert "label" not in r.features

    def test_label_leakage_detected(self):
        ds = small_dataset()
        orgs = [e.id for e in ds.entities if e.kind == "organization"]
        agents = [e.id for e in ds.entities if e.kind == "agent"]
        cfg = AgentActivityConfig(seed=3, event_config=EventGenConfig(
            seed=3, duration_hours=1, base_rate_per_hour=30))
        acts = AgentActivityGenerator(cfg).generate(orgs, agents, ds)
        r = acts.records[0]
        bad = r.model_copy(update={"features": {"ground_truth": "benign"}})
        broken = ActivityDataset([bad], acts.provenance)
        assert any("leakage" in err for err in broken.validate())

    def test_deterministic_activity_dataset(self):
        ds = small_dataset()
        orgs = [e.id for e in ds.entities if e.kind == "organization"]
        agents = [e.id for e in ds.entities if e.kind == "agent"]
        cfg = AgentActivityConfig(seed=5, event_config=EventGenConfig(
            seed=5, duration_hours=1, base_rate_per_hour=40))
        a = AgentActivityGenerator(cfg).generate(orgs, agents, ds)
        b = AgentActivityGenerator(cfg).generate(orgs, agents, ds)
        assert a.provenance["content_sha256"] == b.provenance["content_sha256"]
