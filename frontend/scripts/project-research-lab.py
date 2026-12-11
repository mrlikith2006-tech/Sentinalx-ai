"""Build an aggregate-only catalog from committed research artifacts."""

import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ML = "ml_engine/docs/reports"
QWEN = "knowledge_security/research/results"
CLINE = "digital_twin/research_eval/results/phase5_research_results.json"
REGISTER = "knowledge_security/research/hypotheses/HYPOTHESES.md"


def read(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8-sig"))


def pick(obj, keys):
    return {key: obj[key] for key in keys if key in obj}


def metric(value, low=None, high=None, n=None):
    return {"value": value, "low": low, "high": high, "n": n}


def measures(obj, sentinel=False):
    return {key: metric(None if sentinel and value == -1 else value)
            for key, value in obj.items() if type(value) in (int, float) or value is None}


def record(id_, title, owner, domain, refs, **fields):
    return {"id": id_, "title": title, "owner": owner, "domain": domain, "references": refs,
            "status": "completed", "tags": [], "systems": [], "comparisons": [],
            "limitations": [], "seeds": [], "configuration": {}, "environment": {},
            "trials": [], "command": None, "dataset": {}, "hypothesis": None, **fields}


def comparisons(rows, order):
    fields = ("comparison_id", "label", "metric", "level", "difference", "ci_low", "ci_high",
              "cohens_dz", "p_value", "p_holm", "test", "significance", "caveat",
              "n_seeds", "n_records", "n_pairs", "system_a", "system_b")
    return [dict(pick(row, fields), ablation=order in (3, 7) and any(
        term in row["label"].lower() for term in ("ablation", "without_", "multi_no_", "multi_stale_")
    )) for row in rows]


def ml_records():
    base = f"{ML}/research_eval_v1"
    manifest = read(f"{base}/manifest.json")
    for bundle in read(f"{base}/results.json")["bundles"]:
        index = bundle["order"]
        trials = bundle["trials"]
        statuses = {trial["status"] for trial in trials}
        status = ("failed" if statuses == {"failed"} else "blocked" if statuses and statuses <= {"skipped"}
                  else "completed" if statuses and statuses <= {"completed", "completed_frozen"}
                  else "partial")
        tags = ["frozen artifact"] if "completed_frozen" in statuses else ["synthetic evaluation"]
        if index == 8:
            tags.append("optional")
        systems = [
            {"name": name, "meta": pick(item.get("meta", {}), (
                "model_id", "model_version", "family", "architecture", "feature_set",
                "artifact_hash", "best_params", "candidate_type", "withheld_detector", "condition",
                "thread_limit", "n_clients", "iid", "participation_fraction")),
             "metrics": {key: metric(value["mean"], value.get("ci_low"), value.get("ci_high"), value.get("n"))
                         for key, value in item.get("metrics", {}).items()}}
            for name, item in bundle["systems"].items()
        ]
        yield record(bundle["experiment_id"], bundle["title"], "DeepSeek",
                     "Performance" if index == 10 else "Model evaluation",
                     [f"{base}/{file}" for file in ("results.json", "manifest.json", "protocol.md", "findings.md", "limitations.md")],
                     status=status, tags=tags, systems=systems, seeds=bundle["seeds"], hypothesis=bundle["hypothesis"],
                     configuration=bundle["protocol"], environment=manifest["environment"],
                     trials=[pick(trial, ("seed", "status", "duration_seconds")) for trial in trials],
                     comparisons=comparisons(bundle["comparisons"], index), limitations=bundle["limitations"],
                     command=f"python -m ml_engine.research_evaluation --experiments {index} --resume")


def model_records():
    for key, name in (("baseline_cvfold_v2", "Baseline model training and calibration"),
                      ("transformer_v1", "Transformer training and selection"),
                      ("hybrid_v1", "Hybrid detector and ablations")):
        path = f"{ML}/{key}/run.json"
        source = read(path)
        config = source["config"]
        dataset = pick(source["dataset"], ("dataset_id", "dataset_version", "content_hash", "seed", "split_strategy"))
        environment = pick(source["environment"], ("platform", "python", "numpy", "torch", "transformers", "scikit-learn"))
        refs = [path, f"{ML}/{key}/README.md"]
        command = None
        if key == "baseline_cvfold_v2":
            training_path = f"{ML}/{key}/training_run.json"
            training = read(training_path)
            environment["hardware"] = pick(training["hardware"], (
                "requested_device", "device_used", "device_note", "gpu_available",
                "cpu_count_logical", "cpu_count_physical", "total_memory_mb", "max_threads",
            ))
            refs.extend([training_path, f"{ML}/{key}/training_report.md"])
            command = "python -m ml_engine.training.train --profile gpu_standard --run-id baseline-cvfold-v2b-20261206"
        systems = []
        if key == "hybrid_v1":
            for split in ("validation", "test"):
                for candidate, values in source["splits"][split]["candidates"].items():
                    systems.append({"name": f"{candidate} · {split}", "meta": {"split": split},
                                    "metrics": measures(values)})
        else:
            for model in source["models"]:
                meta = pick(model, ("model_version", "architecture", "artifact_hash", "best_params", "revision"))
                meta.update(pick(model.get("compute", {}), ("device", "batch_size", "epochs_completed", "best_epoch")))
                values = {}
                for label in ("validation", "test"):
                    for name_, item in measures(model.get(f"{label}_metrics", {})).items():
                        values[f"{label}_{name_}"] = item
                latency = model.get("test_latency") or {}
                if "p95" in latency.get("batch_ms", {}):
                    values["test_batch_latency_p95_ms"] = metric(latency["batch_ms"]["p95"])
                systems.append({"name": model["model_id"], "meta": meta, "metrics": values})
        yield record(key.replace("_", "-"), name, "DeepSeek", "Model evaluation", refs,
                     systems=systems, configuration={
                         "run": pick(source, ("run_id", "config_hash", "config_fingerprint", "test_evaluation_policy")),
                         "training": pick(config, ("seed", "cv_folds", "primary_metric", "training", "preprocessing", "calibration_bins", "config_version", "ensemble_id")),
                         "selection": pick(source["selection"], ("criterion", "selected_model_id", "selected_candidate", "selection_uses_test_metrics")),
                     }, environment=environment, command=command,
                     seeds=[config["seed"]] if "seed" in config else [], dataset=dataset,
                     limitations=source.get("limitations", config.get("limitations", [])),
                     status="partial" if source.get("failures") else "completed",
                     tags=["synthetic evaluation"])


def qwen_records():
    bench = read(f"{QWEN}/benchmark_v1.json")
    data = bench["experiments"]
    stats = read(f"{QWEN}/analysis_tables_v1.json")
    cases = [
        ("rag-citation", "RAG citation verification", "RAG security", "exp5_citation_grounding",
         "Pilot-scale evidence. Unsupported recall is high but false positives were observed."),
        ("rag-integrity", "Document integrity ablation", "RAG security", "exp2_integrity_on_off",
         "Synthetic tamper fixture. This measures digest integrity, not factual accuracy."),
        ("rag-trust", "Source trust filtering ablation", "RAG security", "exp3_source_trust_on_off",
         "Precision was unchanged in this small pilot."),
        ("privacy-redaction", "Privacy detection versus redaction", "Privacy", "exp7_detect_vs_redact",
         "Residual and leak checks cover the tested synthetic fixtures."),
        ("multimodal-coverage", "Text versus multimodal assessment", "Multimodal", "exp10_text_vs_multimodal",
         "Image status is format and metadata coverage. OCR accuracy was not measured."),
        ("privacy-overhead", "Privacy processing overhead", "Performance", "exp12_overhead",
         "Component microbenchmark. End-to-end stack overhead remains unmeasured."),
    ]
    for id_, title, domain, key, caveat in cases:
        row = data[key]
        metrics = measures(row)
        if id_ == "rag-citation":
            citation = stats["citation_verification"]
            low, high = citation["unsupported_recall_ci95"]
            outcome = citation["unsupported_detection"]
            metrics["unsupported_recall_wilson"] = metric(outcome["recall"], low, high, outcome["tp"] + outcome["fn"])
            metrics["unsupported_false_positive_rate"] = metric(outcome["false_positive_rate"])
        systems = [{"name": "Pilot measurements", "meta": {}, "metrics": metrics}]
        pairs = {
            "rag-integrity": ("accuracy", "with_integrity_accuracy", "without_integrity_accuracy"),
            "rag-trust": ("precision", "precision_with_trust", "precision_without_trust"),
            "privacy-redaction": ("reported_remaining_entity_count", "redact_residual_entities", "detect_only_exposed_entities"),
        }
        if id_ in pairs:
            metric_name, enabled, disabled = pairs[id_]
            systems = [{"name": label, "meta": {}, "metrics": {metric_name: metric(row[key_])}}
                       for label, key_ in (("Control enabled", enabled), ("Comparison path", disabled))]
            systems.append({"name": "Pilot recorded fields", "meta": {}, "metrics": metrics})
        yield record(id_, title, "Qwen", domain, [f"{QWEN}/benchmark_v1.json", f"{QWEN}/analysis_tables_v1.json",
                     "knowledge_security/research/ablation_studies/ABLATION_STUDY.md"], tags=["exploratory pilot"],
                     systems=systems,
                     configuration=pick(row, ("text_doc_status", "image_doc_status", "multimodal_coverage",
                                               "detection_lift_note", "source", "within_50ms_bound")),
                     environment=pick(bench, ("python",)), limitations=[caveat, stats["caveat"]],
                     command="python -m knowledge_security.research.experiments.benchmark")


def cline_records():
    suite = read(CLINE)
    for row in suite["experiments"]:
        kind = row["kind"]
        status = "pending integrated" if kind == "integration_deferred" else "failed" if row["error"] else "completed"
        yield record(f"twin-{row['id']}", row["title"], "Cline", "Digital Twin",
                     [CLINE, "digital_twin/research_eval/results/RESULTS.md", "digital_twin/research_eval/evaluate.py"],
                     status=status, tags=[{"mock": "mock-based", "component": "component", "integration_deferred": "integration deferred"}[kind]],
                     systems=[{"name": row["title"], "meta": {}, "metrics": measures(row["metrics"], sentinel=True)}],
                     configuration=pick(row, ("trials", "duration_seconds")), limitations=[suite["disclaimer"]])


def hypotheses():
    raw = (ROOT / REGISTER).read_text(encoding="utf-8")
    pattern = r"^## (RQ\d+) — (.*?) \*\*\[(.*?)\]\*\*\s*\n(.*?)(?=^## |\Z)"
    for id_, title, status, body in re.findall(pattern, raw, flags=re.M | re.S):
        pair = re.findall(r"^- \*\*(H[01][^*]*)\*\*: (.*?)(?=^[-#]|\Z)", body, flags=re.M | re.S)
        yield {"id": id_, "title": title, "register_status": status,
               "hypotheses": [{"label": key, "text": " ".join(text.split())} for key, text in pair]}


def finite(value):
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, list):
        return [finite(item) for item in value]
    if isinstance(value, dict):
        return {key: finite(item) for key, item in value.items()}
    return value


questions = list(hypotheses())
plans = [
    record("plan-" + item["id"].lower(), item["title"], "Qwen", "Research plan", [REGISTER],
           status="proposed" if item["register_status"] == "P" else
           "pending integrated" if item["id"] in ("RQ2", "RQ3", "RQ4", "RQ10") else "blocked",
           tags=["hypothesis register"], configuration={"register_status": item["register_status"],
                                                          "hypotheses": item["hypotheses"]},
           limitations=["Planned or confirmatory work from the hypothesis register. Pilot evidence is tracked separately."])
    for item in questions
]
catalog = {
    "schema_version": "1.0.0",
    "experiments": [*ml_records(), *model_records(), *qwen_records(), *cline_records(), *plans],
    "questions": questions,
    "question_source": REGISTER,
}
target = ROOT / "frontend/src/components/research-lab/catalog.json"
target.parent.mkdir(parents=True, exist_ok=True)
target.write_text(json.dumps(finite(catalog), ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8")
