import {
  Button,
  Card,
  DataTable,
  Dialog,
  StatusIndicator,
  type DataColumn,
} from "@/components/ui";
import { DistributionChart } from "@/components/dashboard/dashboard-visuals";
import { percent, readable } from "./privacy-research";
import type { PrivacyPreview } from "./privacy-preview-types";

type Assessment = PrivacyPreview["assessments"][number];
const assessmentColumns: DataColumn<Assessment>[] = [
  { key: "id", header: "Assessment", render: (row) => row.id },
  {
    key: "time",
    header: "Assessed (UTC)",
    render: (row) => <time dateTime={row.assessed_at}>{row.assessed_at}</time>,
  },
  {
    key: "outcome",
    header: "Outcome",
    render: (row) => (
      <StatusIndicator
        label={readable(row.outcome)}
        tone={row.outcome === "UNKNOWN" ? "unknown" : "warning"}
      />
    ),
  },
  {
    key: "classification",
    header: "Classification",
    render: (row) => row.classification,
  },
  {
    key: "review",
    header: "Review",
    render: (row) =>
      row.review_reasons.length ? "Recommended" : "No recommendation shown",
  },
  {
    key: "details",
    header: "Explanation",
    render: (row) => (
      <Dialog
        title={row.id}
        description="Synthetic privacy assessment"
        trigger={
          <Button
            variant="secondary"
            size="sm"
            aria-label={`View explanation for ${row.id}`}
          >
            View explanation
          </Button>
        }
      >
        <p>{row.explanation}</p>
        <dl className="privacy-facts">
          <div>
            <dt>Risk estimate</dt>
            <dd>{percent(row.risk)}</dd>
          </div>
          <div>
            <dt>Assessment configuration version</dt>
            <dd>{row.config_version}</dd>
          </div>
        </dl>
        {row.review_reasons.length > 0 && (
          <>
            <h3>Human review recommendations</h3>
            <ul>
              {row.review_reasons.map((reason) => (
                <li key={reason}>{reason}</li>
              ))}
            </ul>
          </>
        )}
      </Dialog>
    ),
  },
];
type RecordRow = PrivacyPreview["records"][number];
const recordColumns: DataColumn<RecordRow>[] = [
  { key: "ref", header: "Record", render: (row) => row.id },
  {
    key: "classification",
    header: "Classification",
    render: (row) => row.classification,
  },
  { key: "purpose", header: "Purpose", render: (row) => row.purpose },
  {
    key: "expiry",
    header: "Recorded expiry (UTC)",
    render: (row) =>
      row.expires_at ? (
        <time dateTime={row.expires_at}>{row.expires_at}</time>
      ) : (
        "No expiration recorded"
      ),
  },
  {
    key: "state",
    header: "Record state",
    render: (row) => readable(row.state),
  },
];
type Incident = PrivacyPreview["incidents"][number];
const incidentColumns: DataColumn<Incident>[] = [
  { key: "ref", header: "Incident", render: (row) => row.id },
  {
    key: "date",
    header: "Reported (UTC)",
    render: (row) => <time dateTime={row.date}>{row.date}</time>,
  },
  { key: "kind", header: "Kind", render: (row) => readable(row.kind) },
  { key: "severity", header: "Severity", render: (row) => row.severity },
  { key: "records", header: "Record references", render: (row) => row.records },
  { key: "code", header: "Description code", render: (row) => row.code },
];

export function PrivacyPreviewPanel({ data }: { data: PrivacyPreview }) {
  const { policy, redaction } = data;
  const counts = new Map<string, number>();
  for (const row of data.assessments) {
    for (const [type, count] of Object.entries(row.counts_by_type))
      counts.set(type, (counts.get(type) ?? 0) + count);
  }
  return (
    <section
      className="privacy-stack"
      aria-labelledby="privacy-preview-heading"
    >
      <header>
        <h2 id="privacy-preview-heading">Synthetic development preview</h2>
        <p>
          Illustrative organization metadata. All values that imitate sensitive
          fields remain masked.
        </p>
      </header>
      <Card title="Assessment history and data classification">
        <DataTable
          caption="Synthetic privacy assessments"
          columns={assessmentColumns}
          rows={data.assessments}
          getRowId={(row) => row.id}
        />
        <DistributionChart
          items={[...counts].map(([type, value]) => ({
            label: readable(type),
            value,
            tone: "info",
          }))}
          scopeNote="Detected entity types from fixture assessments with available evidence."
        />
      </Card>
      <Card
        title="Redaction assessment"
        description="Both versions contain placeholders only."
      >
        <div className="privacy-grid">
          <div>
            <h3>Before · masked</h3>
            <pre className="privacy-example">{redaction.beforeMasked}</pre>
          </div>
          <div>
            <h3>After · transformed</h3>
            <pre className="privacy-example">{redaction.afterMasked}</pre>
          </div>
        </div>
        <dl className="privacy-facts">
          <div>
            <dt>Redaction status</dt>
            <dd>{readable(redaction.status)}</dd>
          </div>
          <div>
            <dt>Transformation counts</dt>
            <dd>
              {Object.entries(redaction.counts_by_method)
                .map(([method, count]) => `${method} · ${count}`)
                .join(", ")}
            </dd>
          </div>
          <div>
            <dt>Residual detections</dt>
            <dd>{redaction.residual_count}</dd>
          </div>
          <div>
            <dt>Policy / detector</dt>
            <dd>
              {redaction.policy_version} / {redaction.detector_version}
            </dd>
          </div>
          <div>
            <dt>Reported language</dt>
            <dd>{redaction.language}</dd>
          </div>
        </dl>
      </Card>
      <Card
        title="Data governance and retention"
        description="Qwen’s reference retention defaults. Deployments can override them."
      >
        <dl className="privacy-facts">
          <div>
            <dt>Retention policy version</dt>
            <dd>{policy.version}</dd>
          </div>
          <div>
            <dt>Audit retention</dt>
            <dd>{policy.auditDays} days</dd>
          </div>
          <div>
            <dt>Pre-deletion notice</dt>
            <dd>{policy.noticeHours} hours</dd>
          </div>
          {Object.entries(policy.days).map(([classification, days]) => (
            <div key={classification}>
              <dt>{classification}</dt>
              <dd>{days === null ? "No fixed period" : `${days} days`}</dd>
            </div>
          ))}
        </dl>
        <DataTable
          caption="Synthetic record expiration and state"
          columns={recordColumns}
          rows={data.records}
          getRowId={(row) => row.id}
        />
      </Card>
      <Card title="Privacy incident metadata">
        <DataTable
          caption="Synthetic governance incident reports"
          columns={incidentColumns}
          rows={data.incidents}
          getRowId={(row) => row.id}
        />
      </Card>
    </section>
  );
}
