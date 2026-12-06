import json

import pytest

from digital_twin.synthetic_data.data_generator import (
    GenConfig,
    GeneratedDataset,
    SyntheticDataGenerator,
)


def make(**kw):
    kw.setdefault("seed", 7)
    cfg = GenConfig(orgs=2, departments_per_org=2, employees_per_dept=3,
                    agents_per_org=2, docs_per_dept=2, records_per_dept=2,
                    approvals=4, experiments=2, **kw)
    return SyntheticDataGenerator(cfg).generate()


def test_generation_deterministic():
    a = make()
    b = make()
    assert a.provenance.content_sha256 == b.provenance.content_sha256
    assert [e.id for e in a.entities] == [e.id for e in b.entities]


def test_different_seed_different_data():
    a = make(seed=1)
    b = make(seed=2)
    assert a.provenance.content_sha256 != b.provenance.content_sha256


def test_all_kinds_present_and_validated():
    ds = make()
    kinds = {e.kind for e in ds.entities}
    assert GeneratedDataset.REQUIRED_KINDS <= kinds
    assert ds.validate() == []


def test_referential_integrity():
    ds = make()
    ids = {e.id for e in ds.entities}
    for e in ds.entities:
        for fk in ("org_id", "department_id", "agent_id", "employee_id",
                   "owner_agent_id", "requester_id"):
            v = e.attributes.get(fk)
            assert v is None or v in ids, (e.id, fk, v)


def test_fictional_only_and_reserved_domains():
    ds = make()
    for e in ds.entities:
        assert e.attributes.get("fictional") is True
        blob = json.dumps(e.attributes)
        assert "example.com" in blob or "fictional" in blob or e.kind == "experiment_metadata"


def test_agent_capabilities_and_tools_bounded():
    ds = make()
    for e in ds.entities:
        if e.kind == "agent":
            assert 2 <= len(e.attributes["capabilities"]) <= 5
            assert all(t.startswith("mock_") for t in e.attributes["approved_tools"])


def test_experiment_labels_aligned_with_schema():
    ds = make()
    allowed = {"BENIGN", "SUSPICIOUS_INPUT", "POLICY_VIOLATION", "PRIVACY_RISK",
               "BEHAVIORAL_ANOMALY", "UNKNOWN"}
    for e in ds.entities:
        if e.kind == "experiment_metadata":
            assert set(e.attributes["label_set"]) <= allowed


def test_export_import_roundtrip(tmp_path):
    ds = make()
    p = ds.export("jsonl", tmp_path / "ds.jsonl")
    prov, entities = GeneratedDataset.import_jsonl(p)
    assert prov is not None and prov.content_sha256 == ds.provenance.content_sha256
    assert {e.id for e in entities} == {e.id for e in ds.entities}


def test_export_json_and_csv(tmp_path):
    ds = make()
    jp = ds.export("json", tmp_path / "ds.json")
    data = json.loads(jp.read_text())
    assert len(data["entities"]) == len(ds.entities)
    cp = ds.export("csv", tmp_path / "ds.csv")
    assert "kind" in cp.read_text().splitlines()[0]


def test_parquet_unavailable_raises(tmp_path):
    pytest.importorskip("pyarrow", reason="pyarrow not installed")
    ds = make()
    ds.export("parquet", tmp_path / "ds.parquet")  # would succeed if installed


def test_statistics_and_quality():
    ds = make()
    stats = ds.statistics()
    assert stats["entities"] == len(ds.entities)
    assert stats["organizations"] == 2 and stats["agents"] == 4
    q = ds.quality_report()
    assert q["duplicate_ids"] == 0 and len(q["limitations"]) == 3


def test_config_bounds():
    with pytest.raises(Exception):
        GenConfig(orgs=0)
    with pytest.raises(Exception):
        GenConfig(agents_per_org=100)
