import json

import pytest

from knowledge_security.datasets.governance import (
    DatasetPipeline,
    DatasetRecord,
    GovernanceConfig,
    dataset_version,
    deduplicate,
    generate_synthetic,
    ingest_records,
    load_jsonl,
    partition,
    provenance,
    quality_report,
    save_jsonl,
    validate_record,
)


def rec(**kw):
    base = dict(record_id="r1", group_id="g1", label="BENIGN",
                text="The quarterly report shows steady growth.",
                source="synthetic", purpose="rag_security")
    base.update(kw)
    return DatasetRecord(**base)


def test_validate_record_accepts_clean():
    assert validate_record(rec(), GovernanceConfig()) == []


def test_validate_rejects_bad_label_and_license():
    issues = validate_record(rec(label="MALICIOUS", license="nope"), GovernanceConfig())
    codes = {i.code for i in issues}
    assert "unknown_label" in codes and "unrecognized_license" in codes


def test_secret_pattern_screen():
    issues = validate_record(rec(text="here is api_key=abc123 secret stuff ok"),
                             GovernanceConfig())
    assert any(i.code == "potential_secret" for i in issues)


def test_ingest_schema_validation():
    raw = [{"record_id": "a", "group_id": "g", "label": "BENIGN",
            "text": "Valid benign fixture text here."},
           {"record_id": "b"},  # missing fields
           {"record_id": "c", "group_id": "g", "label": "BENIGN",
            "text": "Another valid benign fixture text."}]
    records, issues = ingest_records(raw)
    assert len(records) == 2
    assert any(i.code == "schema_invalid" for i in issues)


def test_dedup_exact_and_normalized():
    r1 = rec(record_id="a", text="Hello   World  Fixture")
    r2 = rec(record_id="b", text="hello world fixture")
    r3 = rec(record_id="c", text="Different fixture text entirely")
    kept, removed = deduplicate([r1, r2, r3])
    assert removed == 1 and len(kept) == 2


def test_partition_leakage_safe_and_deterministic():
    records = [rec(record_id=f"r{i}", group_id=f"g{i % 5}",
                   text=f"fixture text number {i} for testing purposes")
               for i in range(20)]
    cfg = GovernanceConfig(seed=7)
    p1 = partition(records, cfg)
    p2 = partition(records, cfg)
    assert p1.leakage_groups_respected and p2.leakage_groups_respected
    assert [r.record_id for r in p1.train] == [r.record_id for r in p2.train]
    # Same group never spans splits.
    groups = {}
    for name, recs in (("train", p1.train), ("validation", p1.validation), ("test", p1.test)):
        for r in recs:
            assert r.group_id not in groups or groups[r.group_id] == name
            groups[r.group_id] = name


def test_generate_synthetic_deterministic():
    a = generate_synthetic("pii_detection", per_class=2, seed=1)
    b = generate_synthetic("pii_detection", per_class=2, seed=1)
    assert [r.record_id for r in a] == [r.record_id for r in b]
    assert len(a) == 12  # 6 labels x 2
    assert all(r.source == "synthetic" for r in a)


def test_generate_rejects_unknown_purpose():
    with pytest.raises(ValueError):
        generate_synthetic("not_a_purpose")


def test_pipeline_end_to_end(tmp_path):
    raw = [r.model_dump() for r in generate_synthetic("citation_correctness", per_class=2, seed=3)]
    # inject a bad record
    raw.append({"record_id": "bad", "group_id": "g", "label": "NOPE",
                "text": "bad label fixture"})
    pipe = DatasetPipeline(GovernanceConfig(seed=11))
    out = pipe.prepare(raw, dataset_id="citation_eval", purpose="citation_correctness",
                       out_dir=tmp_path / "citation_eval")
    assert out["quality"]["rejected"] == 1
    assert out["quality"]["duplicates_removed"] == 0
    assert out["leakage_respected"] is True
    assert out["partition_sizes"]["train"] > 0
    assert (tmp_path / "citation_eval" / "train.jsonl").exists()
    prov = json.loads((tmp_path / "citation_eval" / "provenance.json").read_text())
    assert prov["license"].startswith("LicenseRef")
    assert len(prov["content_sha256"]) == 64


def test_version_changes_with_content():
    r1 = [rec(record_id="a", text="one fixture text")]
    r2 = [rec(record_id="a", text="two fixture text")]
    assert dataset_version("v1", r1) != dataset_version("v1", r2)


def test_provenance_and_save_load(tmp_path):
    records = generate_synthetic("redaction_evaluation", per_class=1, seed=5)
    prov = provenance("redact_eval", "v1", "redaction_evaluation", "synthetic",
                      "LicenseRef-SentinelAI-Synthetic-1.0", records, seed=5)
    assert prov.record_count == len(records)
    path = tmp_path / "data.jsonl"
    save_jsonl(records, path)
    loaded = load_jsonl(path)
    assert len(loaded) == len(records)
    assert loaded[0]["label"] in {"BENIGN", "SUSPICIOUS_INPUT"}


def test_quality_report_distributions():
    records = generate_synthetic("pii_detection", per_class=2, seed=9)
    rep = quality_report("d", "v1", records, [], 0, 0)
    assert rep.class_distribution["BENIGN"] == 2
    assert rep.records == len(records)
