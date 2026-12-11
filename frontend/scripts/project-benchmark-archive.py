"""Project documented aggregate benchmark evidence, without executing workloads."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TWIN = "digital_twin/research_eval/results/phase5_research_results.json"
ML = "ml_engine/docs/reports/research_eval_v1/results.json"


def read(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8-sig"))


def trial(id_, label, condition, raw, mapping, **extra):
    metrics = {}
    for name, key in mapping.items():
        value = raw.get(key)
        if value is not None and value != -1:
            metrics[name] = {"value": value * 100 if name == "failure" else value}
    return dict(id=id_, label=label, condition=condition, metrics=metrics, **extra)


def record(id_, title, family, workload, config, trials, **extra):
    return dict(id=id_, title=title, family=family, workload=workload,
                config=config, trials=trials, **extra)


archive = read(TWIN)
rows = {row["id"]: row for row in archive["experiments"]}


def twin(id_, family, workload, config, trials, notes, **extra):
    row = rows[id_]
    return record(
        id_, row["title"], family, workload,
        {**config, "archive_trials": row["trials"], "recorded_at": archive["generated_at"]},
        trials, provenance=extra.pop("provenance", "Measured component"), source=TWIN,
        notes=[*notes, archive["disclaimer"]], **extra,
    )


def twin_archive():
    r = rows["exp10"]["metrics"]
    yield twin("exp10", "Reliability", "Fictional failure windows in the reliability runner",
               {"initial_seed": 42, "scenarios": r["scenarios_run"]},
               [trial("suite", "Scenario mean", "Simulated fault windows", r,
                      {"recovery": "mean_recovery_ticks", "failure": "request_failure_rate"})],
               ["Recovery is counted in simulation ticks. It is not a wall-clock outage."],
               provenance="Simulated recovery")
    r = rows["exp11"]["metrics"]
    yield twin("exp11", "Scalability", "Generate fictional enterprise datasets",
               {"seed": 42, "profile": "lightweight", "concurrency": 1, "departments_per_org": 2,
                "employees_per_department": 3, "agents_per_org": 2, "documents_per_department": 2},
               [trial(str(size), f"{size} organizations", f"Requested generator size {size}", r, {
                   "mean": f"size_{size}_mean_ms", "p95": f"size_{size}_p95_ms",
                   "throughput": f"size_{size}_throughput"}, size=size) for size in (2, 6, 18)],
               ["Workload size and requests per sweep point change together in the harness."],
               scaleLabel="Fictional organizations")
    r = rows["exp12"]["metrics"]
    yield twin("exp12", "Latency", "Local permission check with cache disabled",
               {"seed": 42, "profile": "lightweight", "concurrency": 1, "harness_trials": 3, "warmup": 1},
               [trial("local", "Recorded aggregate", "In-process component", r, {
                   "mean": "latency_mean_ms", "p50": "latency_p50_ms", "p95": "latency_p95_ms",
                   "p99": "latency_p99_ms", "throughput": "throughput_per_sec", "failure": "error_rate",
                   "cpu": "cpu_percent_mean", "memory": "peak_memory_mb", "duration": "duration_seconds"})],
               ["This archived aggregate does not include hardware details or raw percentile samples.",
                "The producer uses a zero fallback when CPU or allocation telemetry is unavailable."])
    r = rows["exp13"]["metrics"]
    yield twin("exp13", "Monitoring", "Same local permission-check workload with instrumentation off/on",
               {"profile": "lightweight", "concurrency": 1, "baseline_seed": 42, "instrumented_seed": 43},
               [trial(key, label, f"Seed {seed}", r,
                      {"mean": f"{key}_mean_ms", "p95": f"{key}_p95_ms", "throughput": f"{key}_throughput",
                       **({"monitoring": "overhead_pct"} if key == "instrumented" else {})})
                for key, label, seed in (("bare", "Instrumentation off", 42), ("instrumented", "Instrumentation on", 43))],
               ["The harness runs the same local workload with different recorded seeds. The overhead is relative mean latency."],
               baseline="bare")
    r = rows["exp14"]["metrics"]
    yield twin("exp14", "Compute", "Local CPU permission-check workload",
               {"seed": 42, "profile": "lightweight", "concurrency": 1, "gpu_detected": bool(r["gpu_available"])},
               [trial("cpu", "CPU path", "Local host", r,
                      {"mean": "cpu_mean_latency_ms", "p95": "cpu_p95_ms"})],
               ["GPU availability is recorded separately. The artifact contains no measured GPU utilization or verified GPU workload."])


def ml_archive():
    bundle = next(row for row in read(ML)["bundles"] if row["experiment_id"] == "exp10-resource-constraints")
    fields = {"mean": "latency_mean_ms", "p95": "latency_p95_ms", "throughput": "throughput_rps"}
    for model in ("logreg-tfidf", "svm-tfidf"):
        trials = []
        for condition in ("default-threads", "one-thread"):
            row = bundle["systems"][f"{model}:{condition}"]
            metrics = {}
            for metric, field in fields.items():
                value = row["metrics"].get(field)
                if value and value["mean"] is not None:
                    metrics[metric] = {"value": value["mean"], "low": value["ci_low"],
                                       "high": value["ci_high"], "n": value["n"]}
            trials.append(dict(id=condition, label=condition.replace("-", " "), metrics=metrics,
                               condition=bundle["protocol"]["conditions"][condition]))
        yield record("deepseek-" + model, "Inference thread limits · " + model, "Compute",
                     bundle["protocol"]["measurement"], {"model": model, "seeds": ", ".join(map(str, bundle["seeds"]))},
                     trials, provenance="Measured component", source=ML, baseline="default-threads",
                     throughputUnit="records/s", notes=[bundle["protocol"]["limitations"],
                         "Intervals are recorded aggregate intervals over seeds. The source marks the paired comparison inconclusive."])


out = ROOT / "frontend/src/components/visualization/benchmark-archive.json"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps([*twin_archive(), *ml_archive()], ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8")
