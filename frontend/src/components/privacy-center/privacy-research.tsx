import { Download } from "lucide-react";
import { DistributionChart } from "@/components/dashboard/dashboard-visuals";
import {
  Button,
  Card,
  DataTable,
  MetricCard,
  type DataColumn,
} from "@/components/ui";
import report from "./research.json";

export function percent(value: number | null) {
  return value === null ? "Unavailable" : `${(value * 100).toFixed(1)}%`;
}

export const readable = (value: string) => value.replaceAll("_", " ");

type Language = (typeof report.detection.languages)[number];
type Redaction = (typeof report.redaction)[number];
const localeName = new Intl.DisplayNames(["en"], { type: "language" });
const languageColumns: DataColumn<Language>[] = [
  {
    key: "language",
    header: "Language",
    render: (row) => localeName.of(row.language) ?? row.language,
  },
  {
    key: "support",
    header: "Labeled entities",
    render: (row) => row.tp + row.fn,
  },
  {
    key: "precision",
    header: "Precision",
    render: (row) => percent(row.precision),
  },
  { key: "recall", header: "Recall", render: (row) => percent(row.recall) },
  { key: "f1", header: "F1", render: (row) => percent(row.f1) },
];
const redactionColumns: DataColumn<Redaction>[] = [
  {
    key: "policy",
    header: "Study policy",
    render: (row) => readable(row.policy),
  },
  {
    key: "transformed",
    header: "Entities transformed",
    render: (row) => row.entities_transformed,
  },
  {
    key: "residual",
    header: "Residual detection rate",
    render: (row) => percent(row.residual_detection_rate),
  },
  {
    key: "leak",
    header: "Verbatim leak rate",
    render: (row) => percent(row.verbatim_leak_rate),
  },
  {
    key: "utility",
    header: "Output/input length",
    render: (row) => percent(row.mean_length_ratio),
  },
  {
    key: "review",
    header: "Review rate",
    render: (row) => percent(row.review_rate),
  },
  {
    key: "latency",
    header: "Latency p95",
    render: (row) => `${row.latency_ms_p95.toFixed(3)} ms`,
  },
];

function downloadResearchReport() {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(report, null, 2)], { type: "application/json" }),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = "sentinelai-privacy-synthetic-research-v1.json";
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function PrivacyResearch() {
  const { detection, multimodal, redaction } = report;
  return (
    <section
      className="privacy-stack"
      aria-labelledby="privacy-research-heading"
    >
      <div className="privacy-heading">
        <div>
          <h2 id="privacy-research-heading">Privacy research metrics</h2>
          <p>
            Measured by Qwen on synthetic fixtures, separate from organization
            assessments.
          </p>
        </div>
        <Button
          variant="secondary"
          leadingIcon={<Download size={16} aria-hidden="true" />}
          onClick={downloadResearchReport}
        >
          Export synthetic research JSON
        </Button>
      </div>
      <Card
        title="Sensitive information detection"
        description={`${detection.cases} synthetic cases · ${detection.detector}`}
      >
        <div className="privacy-grid">
          <MetricCard
            label="Precision"
            value={percent(detection.overall.precision)}
          />
          <MetricCard
            label="Recall"
            value={percent(detection.overall.recall)}
          />
          <MetricCard label="F1" value={percent(detection.overall.f1)} />
        </div>
        <DistributionChart
          items={detection.entities.map((row) => ({
            label: readable(row.type),
            value: row.tp,
            tone: "info",
          }))}
          scopeNote="True positive detections by entity type in the synthetic pilot."
        />
        <h3>Multilingual results</h3>
        <DataTable
          caption="Measured synthetic detection by language"
          columns={languageColumns}
          rows={detection.languages}
          getRowId={(row) => row.language}
        />
        <p>NER status: {detection.ner_evaluation}.</p>
      </Card>
      <Card
        title="Redaction quality and utility"
        description={`${redaction[0].cases} synthetic cases per policy.`}
      >
        <DataTable
          caption="Measured synthetic redaction outcomes"
          columns={redactionColumns}
          rows={redaction}
          getRowId={(row) => row.policy}
        />
        <p>
          Residual detection repeats detection on transformed output. Verbatim
          leak rate checks for surviving fixture substrings. The length ratio
          measures size change as a utility proxy. Pseudonymization can be
          reversible through the vault.
        </p>
      </Card>
      <Card
        title="Multimodal document assessment"
        description="Qwen’s E10 synthetic coverage experiment."
      >
        <dl className="privacy-facts">
          <div>
            <dt>Text document status</dt>
            <dd>{readable(multimodal.text_doc_status)}</dd>
          </div>
          <div>
            <dt>Text document entities</dt>
            <dd>{multimodal.text_doc_entities}</dd>
          </div>
          <div>
            <dt>Image document status</dt>
            <dd>{readable(multimodal.image_doc_status)}</dd>
          </div>
          <div>
            <dt>Image assessment coverage</dt>
            <dd>{multimodal.multimodal_coverage}.</dd>
          </div>
        </dl>
        <p>
          These measurements describe fixture coverage. They cannot establish
          complete anonymity or regulatory compliance.
        </p>
        <details>
          <summary>Study sources and limitations</summary>
          <p>
            Source artifacts under{" "}
            <code>knowledge_security/research/results</code>.
          </p>
          <ul>
            {report.sources.map((source) => (
              <li key={source}>
                <code>{source}</code>
              </li>
            ))}
          </ul>
          <ul>
            {report.limitations.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        </details>
      </Card>
    </section>
  );
}
