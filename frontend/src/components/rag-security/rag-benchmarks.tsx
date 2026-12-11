import { Card, DataTable, MetricCard, type DataColumn } from "@/components/ui";
import benchmark from "./benchmarks.json";

export const rate = (value: number | null) =>
  value === null ? "Unavailable" : `${(value * 100).toFixed(1)}%`;
type Row = (typeof benchmark.retrieval)[number];
const ms = (value: number) => `${value.toFixed(3)} ms`;
const columns: DataColumn<Row>[] = [
  {
    key: "method",
    header: "Method / K",
    render: (row) => `${row.method.toUpperCase()} / ${row.k}`,
  },
  {
    key: "p",
    header: "Precision@K",
    render: (row) => rate(row.precision_at_k),
  },
  { key: "r", header: "Recall@K", render: (row) => rate(row.recall_at_k) },
  { key: "mrr", header: "MRR@K", render: (row) => row.mrr_at_k.toFixed(3) },
  { key: "ndcg", header: "nDCG@K", render: (row) => row.ndcg_at_k.toFixed(3) },
  {
    key: "p50",
    header: "Retrieval p50",
    render: (row) => ms(row.retrieval_latency_ms_p50),
  },
  {
    key: "p95",
    header: "Retrieval p95",
    render: (row) => ms(row.retrieval_latency_ms_p95),
  },
  {
    key: "samples",
    header: "Queries / timing samples",
    render: (row) => `${row.quality_query_count} / ${row.latency_samples}`,
  },
];

export function RagBenchmarks() {
  const { citation, retrieval, protocol } = benchmark;
  return (
    <section className="rag-stack" aria-labelledby="rag-study-title">
      <header>
        <h2 id="rag-study-title">RAG research benchmarks</h2>
        <p>
          Measured by Qwen on synthetic fixtures. These results describe the
          study protocol and do not measure your organization.
        </p>
      </header>
      <Card title="Retrieval ranking and latency" description={protocol}>
        <div className="rag-grid">
          {retrieval.map((row) => (
            <div key={row.method} className="rag-chart-group">
              <h3>
                {row.method.toUpperCase()} · top {row.k}
              </h3>
              <ul className="rag-bars">
                <li>
                  <span>Precision</span>
                  <meter
                    min={0}
                    max={1}
                    value={row.precision_at_k}
                    aria-hidden="true"
                  />
                  <strong>{rate(row.precision_at_k)}</strong>
                </li>
                <li>
                  <span>Recall</span>
                  <meter
                    min={0}
                    max={1}
                    value={row.recall_at_k}
                    aria-hidden="true"
                  />
                  <strong>{rate(row.recall_at_k)}</strong>
                </li>
                <li>
                  <span>MRR</span>
                  <meter
                    min={0}
                    max={1}
                    value={row.mrr_at_k}
                    aria-hidden="true"
                  />
                  <strong>{row.mrr_at_k.toFixed(3)}</strong>
                </li>
                <li>
                  <span>nDCG</span>
                  <meter
                    min={0}
                    max={1}
                    value={row.ndcg_at_k}
                    aria-hidden="true"
                  />
                  <strong>{row.ndcg_at_k.toFixed(3)}</strong>
                </li>
              </ul>
            </div>
          ))}
        </div>
        <DataTable
          caption="Measured synthetic retrieval benchmark results"
          columns={columns}
          rows={retrieval}
          getRowId={(row) => row.method}
        />
        <details>
          <summary>Metric definitions</summary>
          <p>
            Precision@K is relevant results divided by K. Recall@K is the share
            of known relevant results retrieved in the first K. Mean reciprocal
            rank averages the reciprocal of the first relevant rank within K.
            nDCG@K discounts lower ranks and normalizes against the ideal
            ranking. Retrieval p50 and p95 describe the reported retrieval stage
            only.
          </p>
        </details>
      </Card>
      <Card
        title="Citation and grounding evaluation"
        description={`${citation.cases} synthetic cases · ${citation.citation_occurrences} citation occurrences`}
      >
        <div className="rag-grid">
          <MetricCard
            label="Citation correctness against gold labels"
            value={rate(citation.citation_precision_gold)}
            detail="Fraction of citation occurrences marked supported by gold evidence."
          />
          <MetricCard
            label="Verifier-estimated citation precision"
            value={rate(citation.citation_precision_estimated)}
            detail="Reported separately from gold-labeled evidence."
          />
          <MetricCard
            label="Citation state accuracy"
            value={rate(citation.state_accuracy)}
            detail={`Agreement with labeled states, including ${citation.unverifiable_gold_cases} unverifiable gold cases.`}
          />
          <MetricCard
            label="Response grounding accuracy"
            value="Unavailable"
            detail="The study reports support-state accuracy and does not publish a separate response-level accuracy."
          />
        </div>
        <details>
          <summary>Source artifacts</summary>
          <p>
            <code>
              knowledge_security/research/results/retrieval_synthetic_v1.json
            </code>{" "}
            and <code>citation_synthetic_v1.json</code>.
          </p>
          <p>
            Retrieval corpus digest <code>{benchmark.corpus_sha256}</code>
          </p>
        </details>
      </Card>
    </section>
  );
}
