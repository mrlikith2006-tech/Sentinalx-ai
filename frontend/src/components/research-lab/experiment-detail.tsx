"use client";

import { useState } from "react";
import Link from "next/link";
import {
  Button,
  Card,
  CodeViewer,
  DataTable,
  SelectField,
  StatusIndicator,
  type DataColumn,
} from "@/components/ui";
import type { Comparison, Experiment } from "./research-types";

export const readable = (value: string) => value.replaceAll("_", " ");
const number = (value?: number | null) =>
  value == null
    ? "Unavailable"
    : value !== 0 && Math.abs(value) < 0.0001
      ? value.toExponential(2)
      : value.toLocaleString("en", { maximumFractionDigits: 4 });

export function ResearchStatus({ status }: { status: string }) {
  return (
    <StatusIndicator
      label={readable(status)}
      tone={
        status === "completed" || status === "completed_frozen"
          ? "success"
          : status === "failed"
            ? "critical"
            : status === "running"
              ? "info"
              : "unknown"
      }
    />
  );
}

function exportRecord(experiment: Experiment) {
  const blob = new Blob(
    [
      JSON.stringify(
        {
          format_version: "1.0.0",
          source: "committed_research_projection",
          experiment,
        },
        null,
        2,
      ),
    ],
    { type: "application/json" },
  );
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `sentinelai-research-${experiment.id}.json`;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function SystemMetrics({ experiment }: { experiment: Experiment }) {
  const available = [
    ...new Set(experiment.systems.flatMap((row) => Object.keys(row.metrics))),
  ];
  const preferred = [
    "test_f1_macro",
    "f1_macro",
    "macro_f1",
    "post_drift_f1",
    "accuracy",
    "precision",
  ];
  const [selection, setSelection] = useState(
    preferred.find((key) => available.includes(key)) ?? available[0] ?? "",
  );
  const systems = experiment.systems.filter(
    (system) => selection in system.metrics,
  );
  const values = systems.flatMap((row) => {
    const metric = row.metrics[selection];
    return [metric?.value, metric?.low, metric?.high].filter(
      (value): value is number => value != null,
    );
  });
  const min = Math.min(0, ...values);
  const max = Math.max(min + 1e-9, 0, ...values);
  const x = (value: number) => (100 * (value - min)) / (max - min);
  const columns: DataColumn<Experiment["systems"][number]>[] = [
    { key: "system", header: "System or condition", render: (row) => row.name },
    {
      key: "value",
      header: readable(selection),
      render: (row) => number(row.metrics[selection]?.value),
    },
    {
      key: "interval",
      header: "Reported interval",
      render: (row) => {
        const metric = row.metrics[selection];
        return metric?.low != null && metric.high != null
          ? `${number(metric.low)} to ${number(metric.high)}`
          : "Unavailable";
      },
    },
    {
      key: "n",
      header: "Reported n",
      render: (row) => number(row.metrics[selection]?.n),
    },
  ];
  return (
    <Card
      title="Evaluation metrics and model comparison"
      description="Each chart uses a single recorded metric. Review the protocol before comparing systems."
    >
      {available.length ? (
        <>
          <SelectField
            label="Evaluation metric"
            value={selection}
            options={available.map((key) => ({
              value: key,
              label: readable(key),
            }))}
            onChange={(event) => setSelection(event.target.value)}
          />
          <ul
            className="lab-bars"
            aria-label={`${readable(selection)} by system`}
          >
            {systems.map((row) => {
              const metric = row.metrics[selection];
              const value = metric?.value;
              return (
                <li key={row.name}>
                  <span>{row.name}</span>
                  <div
                    className="lab-track lab-system-track"
                    aria-hidden="true"
                  >
                    {value != null && (
                      <i
                        data-negative={value < 0}
                        style={{
                          left: `${x(Math.min(0, value))}%`,
                          width: `${Math.abs(x(value) - x(0))}%`,
                        }}
                      />
                    )}
                    {metric?.low != null && metric.high != null && (
                      <i
                        className="lab-system-interval"
                        style={{
                          left: `${x(metric.low)}%`,
                          width: `${x(metric.high) - x(metric.low)}%`,
                        }}
                      />
                    )}
                  </div>
                  <strong>{number(value)}</strong>
                </li>
              );
            })}
          </ul>
          <DataTable
            caption="Recorded metric values, intervals, and sample counts"
            columns={columns}
            rows={systems}
            getRowId={(row) => row.name}
          />
        </>
      ) : (
        <p>No measured outcomes were recorded in this catalog entry.</p>
      )}
    </Card>
  );
}

function StatisticalAnalysis({ rows }: { rows: Comparison[] }) {
  const metrics = [...new Set(rows.map((row) => row.metric))];
  const [metric, setMetric] = useState(metrics[0] ?? "");
  const [ablations, setAblations] = useState(false);
  const comparisons = rows.filter(
    (row) => row.metric === metric && (!ablations || row.ablation),
  );
  const extent = Math.max(
    1e-9,
    ...comparisons.flatMap((row) =>
      [row.ci_low, row.ci_high, row.difference].flatMap((value) =>
        value == null ? [] : [Math.abs(value)],
      ),
    ),
  );
  const effectExtent = Math.max(
    1e-9,
    ...comparisons.flatMap((row) =>
      row.cohens_dz == null ? [] : [Math.abs(row.cohens_dz)],
    ),
  );
  const position = (value: number) => 50 + (50 * value) / extent;
  const columns: DataColumn<Comparison>[] = [
    {
      key: "comparison",
      header: "Contrast (A minus B)",
      render: (row) => (
        <>
          {row.label}
          {row.ablation && <small> · Ablation</small>}
        </>
      ),
    },
    {
      key: "diff",
      header: "Difference",
      render: (row) => number(row.difference),
    },
    {
      key: "interval",
      header: "95% CI",
      render: (row) =>
        row.ci_low != null && row.ci_high != null
          ? `${number(row.ci_low)} to ${number(row.ci_high)}`
          : "Unavailable",
    },
    {
      key: "effect",
      header: "Cohen’s dz",
      render: (row) => number(row.cohens_dz),
    },
    {
      key: "p",
      header: "p / Holm-adjusted p",
      render: (row) => `${number(row.p_value)} / ${number(row.p_holm)}`,
    },
    {
      key: "status",
      header: "Recorded interpretation",
      render: (row) =>
        row.significance ? readable(row.significance) : "Unavailable",
    },
    {
      key: "n",
      header: "Unit / n",
      render: (row) =>
        `${row.level} / ${number(row.n_seeds ?? row.n_records ?? row.n_pairs)}`,
    },
    {
      key: "method",
      header: "Reported test",
      render: (row) => (
        <>
          {row.test ?? "Unavailable"}
          {row.caveat && <p>{row.caveat}</p>}
        </>
      ),
    },
  ];
  return (
    <Card
      title="Statistical analysis and ablations"
      description="Intervals, effect sizes, and significance are transcribed from the recorded comparisons."
    >
      {!rows.length ? (
        <p>
          No paired significance test was published for this entry. Descriptive
          intervals, if present, appear with the evaluation metrics.
        </p>
      ) : (
        <>
          <div className="lab-controls">
            <SelectField
              label="Comparison metric"
              value={metric}
              options={metrics.map((key) => ({
                value: key,
                label: readable(key),
              }))}
              onChange={(event) => setMetric(event.target.value)}
            />
            {rows.some((row) => row.ablation) && (
              <label className="lab-check">
                <input
                  type="checkbox"
                  checked={ablations}
                  onChange={(event) => setAblations(event.target.checked)}
                />{" "}
                Show ablations only
              </label>
            )}
          </div>
          <p>
            The center line represents zero difference. The interpretation
            column preserves the source result, including negative,
            non-significant, and inconclusive comparisons.
          </p>
          <ul
            className="lab-bars"
            aria-label="Confidence intervals for reported differences"
          >
            {comparisons
              .filter(
                (row) =>
                  row.ci_low != null &&
                  row.ci_high != null &&
                  row.difference != null,
              )
              .map((row) => (
                <li key={row.comparison_id}>
                  <span>{row.label}</span>
                  <div className="lab-track lab-diverging" aria-hidden="true">
                    <i
                      className="lab-interval"
                      style={{
                        left: `${position(row.ci_low!)}%`,
                        width: `${position(row.ci_high!) - position(row.ci_low!)}%`,
                      }}
                    />
                    <b
                      className="lab-point"
                      style={{ left: `${position(row.difference!)}%` }}
                    />
                  </div>
                  <strong>
                    {number(row.difference)} [{number(row.ci_low)},{" "}
                    {number(row.ci_high)}]
                  </strong>
                </li>
              ))}
          </ul>
          {comparisons.some((row) => row.cohens_dz != null) && (
            <>
              <h3>Paired effect size · Cohen’s dz</h3>
              <ul
                className="lab-bars"
                aria-label="Reported paired effect sizes"
              >
                {comparisons.flatMap((row) => {
                  const effect = row.cohens_dz;
                  if (effect == null) return [];
                  const width = (50 * Math.abs(effect)) / effectExtent;
                  return [
                    <li key={row.comparison_id}>
                      <span>{row.label}</span>
                      <div
                        className="lab-track lab-diverging"
                        aria-hidden="true"
                      >
                        <i
                          data-negative={effect < 0}
                          style={{
                            left: `${effect < 0 ? 50 - width : 50}%`,
                            width: `${width}%`,
                          }}
                        />
                      </div>
                      <strong>{number(effect)}</strong>
                    </li>,
                  ];
                })}
              </ul>
            </>
          )}
          {comparisons.length ? (
            <DataTable
              caption="Recorded paired comparisons"
              columns={columns}
              rows={comparisons}
              getRowId={(row) => row.comparison_id}
            />
          ) : (
            <p>No recorded ablations match this metric.</p>
          )}
        </>
      )}
    </Card>
  );
}

function Metadata({
  title,
  data,
  empty,
}: {
  title: string;
  data: object;
  empty: string;
}) {
  return (
    <Card title={title}>
      {Object.keys(data).length ? (
        <CodeViewer
          code={JSON.stringify(data, null, 2)}
          language="json"
          title={title}
        />
      ) : (
        <p>{empty}</p>
      )}
    </Card>
  );
}

const trialColumns: DataColumn<Experiment["trials"][number]>[] = [
  { key: "seed", header: "Seed", render: (row) => row.seed },
  {
    key: "status",
    header: "Recorded run status",
    render: (row) => <ResearchStatus status={row.status} />,
  },
  {
    key: "duration",
    header: "Duration (s)",
    render: (row) => number(row.duration_seconds),
  },
];

export function ExperimentDetail({ experiment }: { experiment: Experiment }) {
  const models = experiment.systems.filter(
    (row) => Object.keys(row.meta).length,
  );
  return (
    <div className="lab-stack">
      <Link href="/research-lab">Back to Research Laboratory</Link>
      <header className="lab-heading">
        <div>
          <h1>{experiment.title}</h1>
          <p>
            {experiment.owner} · {experiment.domain}
          </p>
        </div>
        <Button variant="secondary" onClick={() => exportRecord(experiment)}>
          Export record JSON
        </Button>
      </header>
      <div className="lab-tags">
        <ResearchStatus status={experiment.status} />
        {experiment.tags.map((tag) => (
          <StatusIndicator
            key={tag}
            label={tag}
            tone={tag === "mock-based" ? "warning" : "synthetic"}
          />
        ))}
      </div>
      {experiment.hypothesis && (
        <Card title="Recorded hypothesis">
          <p>{experiment.hypothesis}</p>
        </Card>
      )}
      <SystemMetrics experiment={experiment} />
      <StatisticalAnalysis rows={experiment.comparisons} />
      <div className="lab-grid">
        <Metadata
          title="Experiment and training configuration"
          data={experiment.configuration}
          empty="Configuration was not recorded in this artifact."
        />
        <Metadata
          title="Dataset version and provenance"
          data={experiment.dataset}
          empty="This result has no versioned dataset manifest in the catalog."
        />
        <Metadata
          title="Hardware and software environment"
          data={experiment.environment}
          empty="Hardware and runtime fields were not published for this entry."
        />
        <Card title="Random seeds and recorded trials">
          <p>
            {experiment.seeds.length
              ? experiment.seeds.join(", ")
              : "Seed unavailable in this artifact."}
          </p>
          {experiment.trials.length > 0 && (
            <DataTable
              caption="Archive trial statuses"
              columns={trialColumns}
              rows={experiment.trials}
              getRowId={(row) => String(row.seed)}
            />
          )}
        </Card>
      </div>
      <Card title="Model versions and run metadata">
        {models.length ? (
          models.map((row) => (
            <details key={row.name}>
              <summary>{row.name}</summary>
              <CodeViewer
                title="Reported model metadata"
                language="json"
                code={JSON.stringify(row.meta, null, 2)}
              />
            </details>
          ))
        ) : (
          <p>No model version metadata is published for this entry.</p>
        )}
      </Card>
      <Card title="Reproducibility and artifact references">
        {experiment.command && (
          <>
            <p>
              Use a separate checkout or output directory when replaying the
              producer command. Check the source protocol for prerequisites and
              options.
            </p>
            <CodeViewer
              title="Run from repository root with the documented environment"
              language="shell"
              code={experiment.command}
            />
          </>
        )}
        <ul>
          {experiment.references.map((reference) => (
            <li key={reference}>
              <code>{reference}</code>
            </li>
          ))}
        </ul>
        <h3>Limitations</h3>
        {experiment.limitations.length ? (
          <ul>
            {experiment.limitations.map((note, index) => (
              <li key={index}>{note}</li>
            ))}
          </ul>
        ) : (
          <p>
            See the source protocol and limitations. These measurements apply to
            the recorded synthetic or component conditions.
          </p>
        )}
      </Card>
    </div>
  );
}
