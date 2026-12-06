import json

from digital_twin.synthetic_data.agent_activity_generator import (
    AgentActivityConfig,
    AgentActivityGenerator,
)
from digital_twin.synthetic_data.event_generator import (
    ACTIVITY_KINDS,
    GROUND_TRUTH,
    EventGenConfig,
    EventGenerator,
)


def _orgs_agents():
    from uuid import uuid4
    orgs = [str(uuid4()) for _ in range(2)]
    agents = [str(uuid4()) for _ in range(4)]
    return orgs, agents


def test_event_generation_deterministic():
    cfg = EventGenConfig(seed=3, duration_hours=6, base_rate_per_hour=30)
    orgs, agents = _orgs_agents()
    a = EventGenerator(cfg).generate(orgs, agents)
    b = EventGenerator(cfg).generate(orgs, agents)
    assert a.provenance["content_sha256"] == b.provenance["content_sha256"]


def test_event_schema_and_labels():
    cfg = EventGenConfig(seed=5, duration_hours=4, base_rate_per_hour=50,
                         unusual_fraction=0.3)
    gen = EventGenerator(cfg).generate(*_orgs_agents())
    assert gen.events
    assert gen.validate() == []
    for e in gen.events:
        assert e.schema_version == "1.0" and e.producer == "twin"
        assert e.activity in ACTIVITY_KINDS
        assert e.ground_truth == GROUND_TRUTH[e.activity]
        assert "ground_truth" not in e.payload and "label" not in e.payload


def test_session_grouping_and_correlation():
    cfg = EventGenConfig(seed=8, duration_hours=6, base_rate_per_hour=40,
                         session_length_min=20)
    gen = EventGenerator(cfg).generate(*_orgs_agents())
    sessions = {e.session_id for e in gen.events}
    assert len(sessions) >= 2
    for e in gen.events:
        assert e.correlation_id  # all events carry correlation IDs
    # same session shares correlation_id
    by_sess = {}
    for e in gen.events:
        by_sess.setdefault(e.session_id, set()).add(e.correlation_id)
    assert all(len(v) == 1 for v in by_sess.values())


def test_missing_delayed_duplicate_simulation():
    base = EventGenConfig(seed=11, duration_hours=4, base_rate_per_hour=40)
    clean = EventGenerator(base).generate(*_orgs_agents())
    faulted = EventGenerator(EventGenConfig(
        seed=11, duration_hours=4, base_rate_per_hour=40,
        missing_rate=0.2, delayed_rate=0.2, duplicate_rate=0.2)).generate(*_orgs_agents())
    # duplicate_rate adds extra events beyond clean count (minus missing)
    assert len(faulted.events) != len(clean.events)


def test_distribution_shift_changes_activity_mix():
    cfg = EventGenConfig(seed=13, duration_hours=8, base_rate_per_hour=60,
                         unusual_fraction=0.02, distribution_shift_at=0.3,
                         shift_multiplier=10.0)
    gen = EventGenerator(cfg).generate(*_orgs_agents())
    unusual_kinds = {"behavioral_shift", "permission_revoked", "session_expired"}
    unusual_count = sum(1 for e in gen.events if e.activity in unusual_kinds)
    assert unusual_count > 0  # shift produces unusual activity


def test_export_roundtrip_and_statistics(tmp_path):
    cfg = EventGenConfig(seed=17, duration_hours=3, base_rate_per_hour=30)
    gen = EventGenerator(cfg).generate(*_orgs_agents())
    p = gen.export("jsonl", tmp_path / "events.jsonl")
    lines = [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
    assert lines[0]["_provenance"]["fictional_only"] is True
    assert len(lines) - 1 == len(gen.events)
    stats = gen.statistics()
    assert stats["total_events"] == len(gen.events)
    assert stats["sessions"] >= 1


def test_activity_records_grouped_and_labels_separate():
    cfg = AgentActivityConfig(seed=19,
                              event_config=EventGenConfig(
                                  seed=19, duration_hours=5,
                                  base_rate_per_hour=40, unusual_fraction=0.2))
    orgs, agents = _orgs_agents()
    ds = AgentActivityGenerator(cfg).generate(orgs, agents)
    assert ds.records
    assert ds.validate() == []
    for r in ds.records:
        assert "ground_truth" not in r.features and "label" not in r.features
        assert r.event_count == sum(r.activity_counts.values())
        assert r.ground_truth in {"benign", "review", "policy_event",
                                  "infra", "anomalous", "uncertain"}
    stats = ds.statistics()
    assert stats["sessions"] == len(ds.records)


def test_activity_export(tmp_path):
    cfg = AgentActivityConfig(seed=23,
                              event_config=EventGenConfig(seed=23, duration_hours=3,
                                                          base_rate_per_hour=30))
    ds = AgentActivityGenerator(cfg).generate(*_orgs_agents())
    p = ds.export("jsonl", tmp_path / "activity.jsonl")
    lines = p.read_text().splitlines()
    assert len(lines) == len(ds.records) + 1  # + provenance header
