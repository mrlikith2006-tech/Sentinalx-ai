import {
  Card,
  DataTable,
  EmptyState,
  StatusIndicator,
  type DataColumn,
} from "@/components/ui";
import type { Explanation } from "./explanation-contract";

export const kindLabels: Record<Explanation["kind"], string> = {
  global_model: "Global model importance",
  local_prediction: "Individual prediction",
  detector_contributions: "Detector contributions",
  behavioral_anomaly: "Behavioral anomaly",
  graph_node_risk: "Graph node risk",
  graph_relationship_risk: "Graph relationship risk",
  composite_assessment: "Composite assessment",
};

const methodLabels: Record<string, string> = {
  exact_shapley: "Exact Shapley (SHAP)",
  kernel_shap: "KernelSHAP",
  linear_additive: "Linear Shapley",
  integrated_gradients: "Integrated Gradients",
  mean_abs_shap: "Mean absolute SHAP",
  permutation: "Permutation importance",
  linear_coefficient: "Linear coefficients",
  occlusion: "Occlusion",
};

export function methodName(record: Explanation) {
  const method =
    record.provenance.attribution_method ?? record.provenance.importance_method;
  return method
    ? (methodLabels[method] ?? "Unrecognized method")
    : "Reported evidence";
}

const decimal = new Intl.NumberFormat("en", { maximumFractionDigits: 6 });
export const numberText = (value: number | null) =>
  value === null ? "Unavailable" : decimal.format(value);
export const percent = (value: number) => `${numberText(value * 100)}%`;
export const formatTime = (value: string) =>
  new Date(value).toISOString().replace("T", " ").replace("Z", " UTC");

type Evidence = Explanation["evidence"][number];
const evidenceColumns: DataColumn<Evidence>[] = [
  {
    key: "label",
    header: "Evidence",
    render: (row) => (
      <>
        <strong>{row.label}</strong>
        <br />
        {row.description}
      </>
    ),
  },
  {
    key: "status",
    header: "Availability",
    render: (row) => (row.available ? "Available" : "Missing or unavailable"),
  },
  {
    key: "direction",
    header: "Direction",
    render: (row) => (row.available ? row.direction : "Unavailable"),
  },
  {
    key: "contribution",
    header: "Contribution",
    render: (row) =>
      row.available ? numberText(row.contribution) : "Unavailable",
  },
  {
    key: "confidence",
    header: "Evidence confidence",
    render: (row) => (row.available ? percent(row.confidence) : "Unavailable"),
  },
];

function AttributionCharts({ record }: { record: Explanation }) {
  const global = record.kind === "global_model";
  const bars = record.charts.find((chart) => chart.chart === "bars");
  const magnitudes = bars?.chart === "bars" ? bars.series : [];
  const signed = record.evidence
    .filter((row) => row.available)
    .sort((a, b) => a.rank - b.rank);
  const scale =
    Math.max(
      0,
      ...(global
        ? magnitudes.map((row) => row.value)
        : signed.map((row) => row.abs_contribution)),
    ) || 1;
  const waterfall = record.charts.find((chart) => chart.chart === "waterfall");
  const steps = waterfall?.chart === "waterfall" ? waterfall.series : [];
  const minimum = Math.min(0, ...steps.map((step) => step.cumulative));
  const maximum = Math.max(0, ...steps.map((step) => step.cumulative));
  const range = maximum - minimum || 1;

  return (
    <div className="xai-split">
      <Card
        title={
          global
            ? "Global feature importance"
            : "Positive and negative contributions"
        }
        description={methodName(record)}
      >
        {global && magnitudes.length > 0 && (
          <ol className="xai-chart">
            {magnitudes.map((row, index) => (
              <li key={index}>
                <span>{row.label}</span>
                <div className="xai-track" aria-hidden="true">
                  <i style={{ width: `${(100 * row.value) / scale}%` }} />
                </div>
                <strong>{numberText(row.value)}</strong>
              </li>
            ))}
          </ol>
        )}
        {!global && signed.length > 0 && (
          <ol className="xai-chart">
            {signed.map((row) => (
              <li key={row.evidence_id}>
                <span>
                  {row.label} <small>· {row.direction}</small>
                </span>
                <div className="xai-track xai-track-signed" aria-hidden="true">
                  <i
                    data-negative={row.contribution < 0}
                    style={{
                      width: `${(50 * row.abs_contribution) / scale}%`,
                      left: `${row.contribution < 0 ? 50 - (50 * row.abs_contribution) / scale : 50}%`,
                    }}
                  />
                </div>
                <strong>{numberText(row.contribution)}</strong>
              </li>
            ))}
          </ol>
        )}
        {(global ? magnitudes.length === 0 : signed.length === 0) && (
          <EmptyState
            title="Attribution unavailable"
            description="This explanation did not supply values for this chart."
          />
        )}
        {global && bars?.notes.map((note) => <p key={note}>{note}</p>)}
      </Card>
      {!global && (
        <Card
          title="Contribution waterfall"
          description="Cumulative change across the evidence included in the service chart."
        >
          {steps.length ? (
            <>
              <ol className="xai-chart">
                {steps.map((step, index) => {
                  const previous = steps[index - 1]?.cumulative ?? 0;
                  return (
                    <li key={index}>
                      <span>
                        {step.label}{" "}
                        <small>· {numberText(step.contribution)}</small>
                      </span>
                      <div
                        className="xai-track xai-track-step"
                        aria-hidden="true"
                      >
                        <i
                          data-negative={step.contribution < 0}
                          style={{
                            left: `${(100 * (Math.min(previous, step.cumulative) - minimum)) / range}%`,
                            width: `${(100 * Math.abs(step.cumulative - previous)) / range}%`,
                          }}
                        />
                      </div>
                      <strong>{numberText(step.cumulative)} total</strong>
                    </li>
                  );
                })}
              </ol>
              {waterfall?.notes.map((note) => (
                <p key={note}>{note}</p>
              ))}
              <p>
                The chart starts at zero and describes the evidence shown. Read
                the model baseline and output separately.
              </p>
            </>
          ) : (
            <EmptyState
              title="Waterfall unavailable"
              description="The service supplied no cumulative steps for this explanation."
            />
          )}
        </Card>
      )}
    </div>
  );
}

export function ExplanationView({ record }: { record: Explanation }) {
  const missing = record.evidence.filter((row) => !row.available);
  const notes = [
    ...new Set([...record.summary.caveats, ...record.limitations]),
  ];
  return (
    <>
      <Card
        title={record.summary.headline}
        description={`${kindLabels[record.kind]} · ${record.subject_id}`}
      >
        <div className="xai-status">
          <StatusIndicator tone="synthetic" label="Synthetic preview" />
          <StatusIndicator
            tone={record.state.degraded ? "warning" : "info"}
            label={record.state.degraded ? "Degraded evidence" : "Available"}
          />
          {record.state.timeout_reached && (
            <StatusIndicator tone="warning" label="Time limit reached" />
          )}
          {record.state.cache_hit && (
            <StatusIndicator tone="info" label="Cached explanation" />
          )}
          {record.summary.review_recommended && (
            <StatusIndicator tone="warning" label="Review recommended" />
          )}
        </div>
        <p>{record.summary.narrative}</p>
        <dl className="xai-facts">
          <div>
            <dt>Model</dt>
            <dd>
              {record.model.model_id ?? "Unavailable"} ·{" "}
              {record.model.model_version ?? "version unavailable"}
            </dd>
          </div>
          <div>
            <dt>Explanation versions</dt>
            <dd>
              Schema {record.schema_version} · method {record.method_version}
            </dd>
          </div>
          <div>
            <dt>Method</dt>
            <dd>{methodName(record)}</dd>
          </div>
          <div>
            <dt>Generated</dt>
            <dd>
              <time dateTime={record.generated_at}>
                {formatTime(record.generated_at)}
              </time>
            </dd>
          </div>
          <div>
            <dt>Generation duration</dt>
            <dd>{numberText(record.state.elapsed_ms)} ms</dd>
          </div>
          <div>
            <dt>Model output · {record.score.label}</dt>
            <dd>
              {numberText(record.score.value)} · baseline{" "}
              {numberText(record.score.baseline)}
            </dd>
          </div>
          <div>
            <dt>Confidence</dt>
            <dd>
              {percent(record.confidence.value)} · {record.confidence.tier}
            </dd>
          </div>
          <div>
            <dt>Uncertainty</dt>
            <dd>
              {percent(record.uncertainty.score)} · {record.uncertainty.tier}
            </dd>
          </div>
          <div>
            <dt>Evidence coverage</dt>
            <dd>
              {percent(record.confidence.coverage)} · {missing.length}{" "}
              unavailable rows shown
            </dd>
          </div>
        </dl>
        <p>
          {record.uncertainty.interpretation} Confidence is a heuristic for
          reviewing evidence. It has no calibrated probability interpretation.
        </p>
        {record.uncertainty.reasons.length > 0 && (
          <ul>
            {record.uncertainty.reasons.map((reason, index) => (
              <li key={index}>{reason}</li>
            ))}
          </ul>
        )}
        <details>
          <summary>Method caveats and record identity</summary>
          <p>
            Explanation <code>{record.explanation_id}</code>
          </p>
          <p>
            Producer hash <code>{record.explanation_hash}</code>
          </p>
          {notes.length > 0 && (
            <ul>
              {notes.map((note) => (
                <li key={note}>{note}</li>
              ))}
            </ul>
          )}
        </details>
      </Card>
      <AttributionCharts record={record} />
      <Card
        title="Evidence details"
        description="Returned contributions and confidence for each available factor."
      >
        <DataTable
          caption="Explanation evidence"
          columns={evidenceColumns}
          rows={record.evidence}
          getRowId={(row) => row.evidence_id}
        />
      </Card>
    </>
  );
}
