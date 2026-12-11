import research from "@/components/research-lab/catalog.json";
import type { Experiment } from "@/components/research-lab/research-types";
import benchmarks from "@/components/visualization/benchmark-archive.json";
import {
  metricDefinitions,
  metricUnit,
  type BenchmarkMetric,
  type BenchmarkRecord,
} from "@/components/visualization/benchmark-types";
import rag from "@/components/rag-security/benchmarks.json";
import type { ArchiveIndex, ArchiveOption } from "./report-catalog";

const archived: Experiment[] = research.experiments;
const benchmarkRecords = benchmarks as BenchmarkRecord[];
const readable = (value: string) => value.replaceAll("_", " ");
const version = (value: object, key: string) => {
  const entry: unknown = Object.getOwnPropertyDescriptor(value, key)?.value;
  return typeof entry === "string" ? entry : undefined;
};

function selectExperiments(ids: string[], metrics: string[]) {
  return ids.flatMap((id) => {
    const item = archived.find((row) => row.id === id);
    if (!item) return [];
    const key =
      metrics.find((metric) =>
        item.systems.some((row) => row.metrics[metric]?.value != null),
      ) ?? Object.keys(item.systems[0]?.metrics ?? {})[0];
    if (!key) return [];
    const records = item.systems.filter(
      (row) => row.metrics[key] !== undefined,
    );
    const modelVersions = records.flatMap((row) => {
      const model = version(row.meta, "model_version");
      return model ? [model] : [];
    });
    return [
      {
        id: item.id,
        label: item.title,
        subtitle: item.title,
        source: item.references[0],
        designation: item.tags.join(" · "),
        coverage: `${records.length} recorded systems or conditions. Metric: ${readable(key)}.`,
        period: "Recorded study scope",
        columns: [
          "System / condition",
          readable(key),
          "Reported CI lower",
          "Reported CI upper",
          "n",
          "Model version",
        ],
        rows: records.map((row) => {
          const value = row.metrics[key];
          return [
            row.name,
            value?.value ?? null,
            value?.low ?? null,
            value?.high ?? null,
            value?.n ?? null,
            version(row.meta, "model_version") ?? null,
          ];
        }),
        modelVersion: [...new Set(modelVersions)].join(", ") || undefined,
        datasetVersion: version(item.dataset, "dataset_version"),
        limitations: [
          ...item.limitations,
          "Synthetic or component study. Compare systems only within their reported protocol. Missing intervals or versions remain unavailable.",
        ],
        chart: {
          title: readable(key),
          unit: key.endsWith("_ms") ? "ms" : "reported scale",
          points: records.flatMap((row) => {
            const value = row.metrics[key]?.value;
            return value == null ? [] : [{ label: row.name, value }];
          }),
        },
      } satisfies ArchiveOption,
    ];
  });
}

function benchmarkReports(): ArchiveOption[] {
  return benchmarkRecords.flatMap((item) => {
    const keys = [
      ...new Set(item.trials.flatMap((row) => Object.keys(row.metrics))),
    ] as BenchmarkMetric[];
    return keys.map((metric) => {
      const unit = metricUnit(metric, item);
      return {
        id: `${item.id}:${metric}`,
        label: `${item.title} · ${metricDefinitions[metric][0]}`,
        subtitle: `${item.title} · ${item.workload}`,
        source: item.source,
        designation: item.provenance,
        coverage:
          "Recorded conditions within one benchmark. Unreported measurements are unavailable.",
        period: "Recorded benchmark scope",
        recordedAt:
          typeof item.config.recorded_at === "string"
            ? item.config.recorded_at
            : undefined,
        columns: [
          "Condition",
          "Workload details",
          `${metricDefinitions[metric][0]} (${unit})`,
          "CI lower",
          "CI upper",
          "n",
        ],
        rows: item.trials.map((row) => {
          const measurement = row.metrics[metric];
          return [
            row.label,
            row.condition,
            measurement?.value ?? null,
            measurement?.low ?? null,
            measurement?.high ?? null,
            measurement?.n ?? null,
          ];
        }),
        limitations: [
          ...item.notes,
          `Recorded configuration: ${Object.entries(item.config)
            .map(
              ([key, value]) => `${readable(key)} = ${value ?? "unavailable"}`,
            )
            .join(" · ")}`,
        ],
        chart: {
          title: metricDefinitions[metric][0],
          unit,
          points: item.trials.flatMap((row) => {
            const measurement = row.metrics[metric];
            return measurement
              ? [
                  {
                    label: row.label,
                    condition: row.condition,
                    value: measurement.value,
                  },
                ]
              : [];
          }),
        },
      } satisfies ArchiveOption;
    });
  });
}

function ablationReports(): ArchiveOption[] {
  return archived
    .filter((item) => item.comparisons.some((row) => row.ablation))
    .map((item) => {
      const rows = item.comparisons.filter((row) => row.ablation);
      return {
        id: item.id,
        label: item.title,
        subtitle: item.title,
        source: item.references[0],
        designation: item.tags.join(" · "),
        coverage: "Reported paired ablation contrasts.",
        columns: [
          "Contrast",
          "Metric",
          "Difference (A minus B)",
          "CI lower",
          "CI upper",
          "Holm-adjusted p",
          "Recorded interpretation",
        ],
        rows: rows.map((row) => [
          row.label,
          readable(row.metric),
          row.difference ?? null,
          row.ci_low ?? null,
          row.ci_high ?? null,
          row.p_holm ?? null,
          row.significance ?? null,
        ]),
        limitations: [
          ...item.limitations,
          "Source comparisons preserve negative, non-significant and inconclusive results. Review the original protocol for split and correction details.",
        ],
        period: "Recorded ablation study",
      };
    });
}

const ragReport: ArchiveOption = {
  id: "qwen-retrieval",
  label: "Qwen retrieval benchmark",
  subtitle: rag.protocol,
  source: "knowledge_security/research/results/retrieval_synthetic_v1.json",
  designation: "Measured synthetic retrieval pilot",
  coverage:
    "Local retrieval benchmark with synthetic authorization and privacy dependencies.",
  columns: [
    "Method",
    "K",
    "Precision@K",
    "Recall@K",
    "MRR@K",
    "nDCG@K",
    "P95 latency (ms)",
    "Timing samples",
  ],
  rows: rag.retrieval.map((row) => [
    row.method,
    row.k,
    row.precision_at_k,
    row.recall_at_k,
    row.mrr_at_k,
    row.ndcg_at_k,
    row.retrieval_latency_ms_p95,
    row.latency_samples,
  ]),
  period: "Recorded retrieval pilot",
  limitations: [
    "Synthetic pilot with no generation. Similarity and ranking metrics do not establish factual correctness.",
    `Corpus digest: ${rag.corpus_sha256}`,
  ],
  chart: {
    title: "Retrieval ranking",
    unit: "nDCG@K (0–1)",
    points: rag.retrieval.map((row) => ({
      label: row.method,
      value: row.ndcg_at_k,
      condition: `K=${row.k} · ${row.quality_query_count} evaluation queries`,
    })),
  },
};

const citationReport: ArchiveOption = {
  id: "qwen-citations",
  label: "Qwen citation verification pilot",
  subtitle: `${rag.citation.cases} cases · ${rag.citation.citation_occurrences} citation occurrences`,
  source: "knowledge_security/research/results/citation_synthetic_v1.json",
  designation: "Measured synthetic citation pilot",
  coverage: "Reported citation correctness and support-state measurements.",
  columns: ["Measure", "Recorded value"],
  rows: [
    ["Gold-evidence citation precision", rag.citation.citation_precision_gold],
    [
      "Verifier-estimated citation precision",
      rag.citation.citation_precision_estimated,
    ],
    ["Citation state accuracy", rag.citation.state_accuracy],
    ["Unverifiable gold cases", rag.citation.unverifiable_gold_cases],
  ],
  period: "Recorded citation pilot",
  limitations: [
    "Citation evidence is separate from factual correctness. No separately measured response-level grounding accuracy was published.",
  ],
};

export function buildReportArchive(): ArchiveIndex {
  return {
    behavioral: selectExperiments(
      ["exp04-behavioral-vs-nonbehavioral"],
      ["f1_macro"],
    ),
    graph: selectExperiments(["exp05-graph-vs-nongraph"], ["f1_macro"]),
    xai: selectExperiments(
      ["exp09-xai-fidelity-stability-overhead"],
      ["elapsed_ms_mean"],
    ),
    rag: [ragReport, citationReport],
    twin: selectExperiments(
      ["twin-exp01", "twin-exp10", "twin-exp11", "twin-exp13", "twin-exp15"],
      [
        "task_completion_rate",
        "mean_recovery_ticks",
        "size_2_mean_ms",
        "overhead_pct",
        "identical_hash_sequences",
      ],
    ),
    research: selectExperiments(
      [
        "exp06-static-vs-adaptive",
        "exp07-single-vs-multi-agent",
        "exp08-centralized-vs-federated",
        "rag-trust",
        "privacy-redaction",
        "multimodal-coverage",
      ],
      [
        "f1_macro",
        "post_drift_f1",
        "precision",
        "reported_remaining_entity_count",
      ],
    ),
    models: selectExperiments(
      [
        "baseline-cvfold-v2",
        "transformer-v1",
        "exp02-traditional-vs-transformer",
        "exp03-individual-vs-hybrid",
      ],
      ["test_f1_macro", "f1_macro", "macro_f1"],
    ),
    benchmark: benchmarkReports(),
    ablation: ablationReports(),
  };
}
