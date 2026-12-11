import type {
  BenchmarkJob,
  BenchmarkRequest,
} from "@/lib/api/twin-benchmark-contract";
import {
  measured,
  type BenchmarkRecord,
  type BenchmarkTrial,
} from "./benchmark-types";

const profiles = {
  lightweight: {
    concurrency: 1,
    warmup: 1,
    trials: 3,
    max_requests: 50,
    time_budget_seconds: 10,
  },
  standard: {
    concurrency: 4,
    warmup: 3,
    trials: 5,
    max_requests: 200,
    time_budget_seconds: 30,
  },
  extended: {
    concurrency: 8,
    warmup: 5,
    trials: 10,
    max_requests: 1000,
    time_budget_seconds: 120,
  },
};

const families = {
  latency: "Latency",
  memory: "Memory",
  scalability: "Scalability",
  reliability: "Reliability",
} as const;
const workloads = {
  latency: "In-process sum of 100 synthetic integers",
  memory: "Allocate a synthetic list and sum a ten-item window",
  scalability: "Sum a synthetic range, capped at 50 items per invocation",
  reliability:
    "Inject bounded failure windows into an in-process mock dependency",
} as const;

export function liveBenchmarkRecord(
  job: BenchmarkJob,
  request: BenchmarkRequest,
): BenchmarkRecord | null {
  if (job.status !== "completed" || !job.result) return null;
  if (job.benchmark !== "unknown" && job.benchmark !== request.benchmark)
    return null;
  const result = "results" in job.result ? job.result.results : [job.result];
  if (
    !result.length ||
    result.some(
      (row) => "failure_kind" in row !== (request.benchmark === "reliability"),
    )
  )
    return null;
  const trials = result.map<BenchmarkTrial>((row, index) => {
    if ("failure_kind" in row)
      return {
        id: String(index),
        label: row.failure_kind.replaceAll("_", " "),
        condition: `${row.dependency} · fault window ${row.failure_window.join("–")}`,
        metrics: {
          recovery: measured(row.recovery_ticks),
          failure: measured(row.failure_rate * 100),
          throughput: measured(row.throughput_calls_per_sec),
          duration: measured(row.duration_ms / 1000),
        },
        metadata: {
          seed: row.seed,
          total_calls: row.total_calls,
          failures: row.failures,
          notes: row.notes,
        },
      };
    const sizeText = /_(\d+)$/.exec(row.benchmark)?.[1];
    const size = sizeText ? Number(sizeText) : undefined;
    const { stats, hardware } = row;
    return {
      id: String(index),
      label: size === undefined ? row.benchmark : `Size ${size}`,
      size,
      condition: `${row.profile} · seed ${row.seed} · ${hardware.platform ?? "host unspecified"}`,
      metrics: {
        mean: measured(stats.mean_ms),
        median: measured(stats.median_ms),
        p50: measured(stats.p50_ms),
        p95: measured(stats.p95_ms),
        p99: stats.n >= 100 ? measured(stats.p99_ms) : undefined,
        throughput: measured(row.throughput_per_sec),
        failure: measured(row.error_rate * 100),
        cpu: measured(row.cpu_percent_mean),
        memory: measured(row.peak_memory_mb),
        gpu:
          hardware.gpu?.available === true
            ? measured(row.gpu_utilization)
            : undefined,
        duration:
          request.benchmark === "memory"
            ? undefined
            : measured(row.duration_seconds),
      },
      metadata: {
        samples: stats.n,
        profile: row.profile,
        started_at: row.started_at,
        seed: row.seed,
        reproducibility_hash: row.reproducibility_hash || null,
        notes: row.notes,
        p99_note: stats.p99_note ?? null,
        platform: hardware.platform ?? null,
        python: hardware.python ?? null,
        logical_cpus: hardware.cpu_count ?? null,
        gpu_detected: hardware.gpu?.available ?? null,
        gpu_model: hardware.gpu?.name ?? null,
        gpu_count: hardware.gpu?.count ?? null,
        psutil_available: hardware.psutil_available ?? null,
      },
    };
  });
  const profile = profiles[request.profile];
  const config =
    request.benchmark === "reliability"
      ? {
          seed: request.seed,
          profile: "Fixed reliability suite",
          concurrency: 1,
        }
      : {
          seed: request.seed,
          profile: request.profile,
          ...profile,
          ...(request.benchmark === "memory"
            ? { concurrency: 1, time_budget_seconds: null }
            : request.benchmark === "scalability"
              ? { trials: Math.max(2, Math.floor(profile.trials / 2)) }
              : {}),
        };
  return {
    id: job.job_id,
    title: `${families[request.benchmark]} · Twin job`,
    family: families[request.benchmark],
    provenance:
      request.benchmark === "reliability"
        ? "Simulated recovery"
        : "Measured component",
    source: "GET /twin/v1/benchmarks/{job_id}",
    workload: workloads[request.benchmark],
    config,
    trials,
    scaleLabel:
      request.benchmark === "scalability"
        ? "Requested workload size"
        : undefined,
    notes: [
      "These bounded local workloads use synthetic inputs. They do not measure production performance.",
      ...(request.benchmark === "reliability"
        ? [
            "Recovery uses simulation ticks. Throughput and runtime describe the local mock runner.",
          ]
        : request.benchmark === "memory"
          ? [
              "The memory runner is serial and reports peak Python allocation. Its duration field is a placeholder and is omitted.",
            ]
          : request.benchmark === "scalability"
            ? [
                "The request cap changes with workload size. Concurrent profiles also cap each batch by concurrency.",
              ]
            : [
                "P99 requires at least 100 successful latency samples. Memory is peak Python allocation.",
              ]),
    ],
  };
}
