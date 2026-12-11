import { z } from "zod";

export const benchmarkKind = z.enum([
  "latency",
  "memory",
  "scalability",
  "reliability",
]);
export const benchmarkProfile = z.enum(["lightweight", "standard", "extended"]);
export const benchmarkRequest = z.strictObject({
  benchmark: benchmarkKind,
  profile: benchmarkProfile,
  seed: z.number().int().min(-2147483648).max(2147483647),
});
const optionalNumber = z.number().nullish();

const latencyStats = z.object({
  n: z.number().int().nonnegative(),
  mean_ms: optionalNumber,
  median_ms: optionalNumber,
  min_ms: optionalNumber,
  max_ms: optionalNumber,
  stdev_ms: optionalNumber,
  p50_ms: optionalNumber,
  p95_ms: optionalNumber,
  p99_ms: optionalNumber,
  p99_note: z.string().optional(),
});

export const componentBenchmarkResult = z.object({
  benchmark: z.string(),
  profile: z.string(),
  seed: z.number().int(),
  started_at: z.iso.datetime({ offset: true }),
  duration_seconds: z.number().nonnegative(),
  hardware: z.object({
    platform: z.string().nullish(),
    python: z.string().nullish(),
    cpu_count: optionalNumber,
    gpu: z
      .object({
        available: z.boolean(),
        name: z.string().nullish(),
        count: optionalNumber,
      })
      .optional(),
    psutil_available: z.boolean().optional(),
  }),
  stats: latencyStats,
  throughput_per_sec: optionalNumber,
  error_rate: z.number().min(0).max(1),
  peak_memory_mb: optionalNumber,
  cpu_percent_mean: optionalNumber,
  gpu_utilization: optionalNumber,
  notes: z.string(),
  reproducibility_hash: z.string(),
});

export const reliabilityBenchmarkResult = z.object({
  benchmark: z.literal("reliability"),
  dependency: z.string(),
  failure_kind: z.string(),
  failure_window: z.tuple([
    z.number().int().nonnegative(),
    z.number().int().nonnegative(),
  ]),
  total_calls: z.number().int().nonnegative(),
  failures: z.number().int().nonnegative(),
  failure_rate: z.number().min(0).max(1),
  recovery_ticks: z.number().nonnegative(),
  post_recovery_success_rate: z.number().min(0).max(1),
  throughput_calls_per_sec: z.number().nonnegative(),
  duration_ms: z.number().nonnegative(),
  seed: z.number().int(),
  notes: z.string(),
});

const result = z.union([
  componentBenchmarkResult,
  z.object({
    results: z
      .array(z.union([componentBenchmarkResult, reliabilityBenchmarkResult]))
      .max(200),
  }),
]);

export const benchmarkJob = z.object({
  job_id: z.uuid(),
  benchmark: z.union([benchmarkKind, z.literal("unknown")]),
  status: z.enum(["queued", "running", "completed", "failed"]),
  result: result.nullish(),
  error: z.string().nullish(),
});

export type BenchmarkRequest = z.infer<typeof benchmarkRequest>;
export type BenchmarkJob = z.infer<typeof benchmarkJob>;
