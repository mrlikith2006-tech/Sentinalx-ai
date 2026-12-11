export const metricDefinitions = {
  mean: ["Mean latency", "ms", "Latency"],
  median: ["Median latency", "ms", "Latency"],
  p50: ["P50 latency", "ms", "Latency"],
  p95: ["P95 latency", "ms", "Latency"],
  p99: ["P99 latency", "ms", "Latency"],
  throughput: ["Throughput", "calls/s", "Throughput"],
  failure: ["Request failure rate", "%", "Throughput"],
  cpu: ["Mean CPU utilization", "%", "Resources"],
  memory: ["Peak allocated memory", "MB", "Resources"],
  memory_utilization: ["Memory utilization", "%", "Resources"],
  gpu: ["GPU utilization", "reported units", "Resources"],
  storage: ["Storage utilization", "%", "Resources"],
  model_load: ["Model loading time", "ms", "Timing"],
  startup: ["Service startup time", "ms", "Timing"],
  event: ["Event processing latency", "ms", "Timing"],
  simulation: ["Simulation execution time", "s", "Timing"],
  duration: ["Benchmark wall time", "s", "Timing"],
  recovery: ["Recovery time", "virtual ticks", "Recovery"],
  monitoring: ["Monitoring overhead", "%", "Timing"],
} as const;

export type BenchmarkMetric = keyof typeof metricDefinitions;
export type Measurement = {
  value: number;
  low?: number;
  high?: number;
  n?: number;
};
export type BenchmarkMetadata = Record<
  string,
  string | number | boolean | null | undefined
>;
export type BenchmarkTrial = {
  id: string;
  label: string;
  condition: string;
  metrics: Partial<Record<BenchmarkMetric, Measurement>>;
  size?: number;
  metadata?: BenchmarkMetadata;
};
export type BenchmarkRecord = {
  id: string;
  title: string;
  family:
    | "Latency"
    | "Memory"
    | "Scalability"
    | "Reliability"
    | "Monitoring"
    | "Compute";
  provenance: "Measured component" | "Simulated recovery" | "Mock result";
  source: string;
  workload: string;
  config: BenchmarkMetadata;
  notes: string[];
  trials: BenchmarkTrial[];
  baseline?: string;
  scaleLabel?: string;
  throughputUnit?: string;
};

export function measured(
  value: number | null | undefined,
  signed = false,
): Measurement | undefined {
  return typeof value === "number" &&
    Number.isFinite(value) &&
    value !== -1 &&
    (signed || value >= 0)
    ? { value }
    : undefined;
}

export function metricUnit(metric: BenchmarkMetric, record: BenchmarkRecord) {
  return metric === "throughput"
    ? (record.throughputUnit ?? "calls/s")
    : metricDefinitions[metric][1];
}
