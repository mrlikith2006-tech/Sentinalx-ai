import { useState } from "react";
import {
  Card,
  DataTable,
  EmptyState,
  SelectField,
  type DataColumn,
} from "@/components/ui";
import {
  metricDefinitions,
  metricUnit,
  type BenchmarkMetric,
  type BenchmarkRecord,
  type BenchmarkTrial,
  type Measurement,
} from "./benchmark-types";

export const numeric = (value?: number) =>
  value === undefined
    ? "Unavailable"
    : value !== 0 && Math.abs(value) < 0.0001
      ? value.toExponential(2)
      : value.toLocaleString("en", { maximumFractionDigits: 4 });

function Plot({
  rows,
  label,
  unit,
}: {
  rows: { id: string; label: string; measurement?: Measurement }[];
  label: string;
  unit: string;
}) {
  const values = rows.flatMap((row) => {
    const m = row.measurement;
    return m
      ? [m.value, m.low, m.high].filter(
          (v): v is number => typeof v === "number",
        )
      : [];
  });
  const lo = Math.min(0, ...values);
  const max = Math.max(1e-9, ...values);
  const x = (value: number) => (100 * (value - lo)) / (max - lo);
  return (
    <ul className="bench-bars" aria-label={label}>
      {rows.map((row) => {
        const m = row.measurement;
        const hasInterval = m?.low != null && m.high != null;
        return (
          <li key={row.id}>
            <span>{row.label}</span>
            <div className="bench-track" aria-hidden="true">
              {m && (
                <span
                  style={{
                    left: `${x(Math.min(0, m.value))}%`,
                    width: `${Math.abs(x(m.value) - x(0))}%`,
                  }}
                />
              )}
              {hasInterval && (
                <i
                  style={{
                    left: `${x(m.low!)}%`,
                    width: `${x(m.high!) - x(m.low!)}%`,
                  }}
                />
              )}
            </div>
            <strong>
              {m ? `${numeric(m.value)} ${unit}` : "Unavailable"}
              {hasInterval && (
                <small>
                  Reported CI {numeric(m.low)} to {numeric(m.high)}
                  {m.n !== undefined ? ` · n=${m.n}` : ""}
                </small>
              )}
            </strong>
          </li>
        );
      })}
    </ul>
  );
}

export function LatencyDistribution({ trial }: { trial: BenchmarkTrial }) {
  const fields = ["mean", "median", "p50", "p95", "p99"] as const;
  return (
    <Card
      title="Latency distribution"
      description={`${trial.label} · reported summary statistics. Raw samples are not included.`}
    >
      <Plot
        label="Reported latency statistics"
        unit="ms"
        rows={fields.map((id) => ({
          id,
          label: metricDefinitions[id][0],
          measurement: trial.metrics[id],
        }))}
      />
      <p>
        Median and P50 are shown separately because the producer can calculate
        them differently. P99 is absent when the producer has insufficient
        samples or did not record it.
      </p>
    </Card>
  );
}

export function BenchmarkMetricChart({
  record,
  group,
}: {
  record: BenchmarkRecord;
  group:
    "Throughput" | "Resources" | "Timing" | "Recovery" | "Confidence intervals";
}) {
  const options = (Object.keys(metricDefinitions) as BenchmarkMetric[]).filter(
    (key) =>
      group === "Confidence intervals"
        ? record.trials.some(
            (row) =>
              row.metrics[key]?.low != null && row.metrics[key]?.high != null,
          )
        : metricDefinitions[key][2] === group,
  );
  const [selection, setSelection] = useState<BenchmarkMetric>();
  const firstRecorded = options.find((key) =>
    record.trials.some((trial) => trial.metrics[key]),
  );
  const key = selection ?? firstRecorded ?? options[0];
  return (
    <Card
      title={
        group === "Recovery"
          ? "Recovery time"
          : group === "Timing"
            ? "Execution and overhead"
            : group
      }
    >
      {key ? (
        <>
          {options.length > 1 && (
            <SelectField
              label={`${group} metric`}
              value={key}
              options={options.map((value) => ({
                value,
                label: metricDefinitions[value][0],
              }))}
              onChange={(event) =>
                setSelection(event.target.value as BenchmarkMetric)
              }
            />
          )}
          <Plot
            label={metricDefinitions[key][0]}
            unit={metricUnit(key, record)}
            rows={record.trials.map((trial) => ({
              id: trial.id,
              label: trial.label,
              measurement: trial.metrics[key],
            }))}
          />
          {group === "Confidence intervals" && (
            <p>
              Interval endpoints and sample counts are copied from the study.
              The plotted intervals do not imply a verified difference between
              conditions.
            </p>
          )}
        </>
      ) : (
        <EmptyState
          title="No intervals reported"
          description="This record does not publish uncertainty bounds."
        />
      )}
    </Card>
  );
}

export function ScalabilityTrend({ record }: { record: BenchmarkRecord }) {
  const [metric, setMetric] = useState<"p95" | "throughput">("p95");
  const points = record.trials
    .flatMap((trial) => {
      const observation = trial.metrics[metric];
      return trial.size !== undefined && observation
        ? [{ size: trial.size, value: observation.value, id: trial.id }]
        : [];
    })
    .sort((first, second) => first.size - second.size);
  const keys = record.trials.filter((trial) => trial.size !== undefined);
  if (!record.scaleLabel || !keys.length) return null;
  const width = 620;
  const height = 168;
  const minX = points[0]?.size ?? 0;
  const maxX = points.at(-1)?.size ?? 0;
  const maxY = Math.max(1e-9, ...points.map((point) => point.value));
  const x = (value: number) =>
    47 +
    (maxX === minX
      ? (width - 94) / 2
      : ((value - minX) / (maxX - minX)) * (width - 94));
  const y = (value: number) => height - 29 - (value / maxY) * (height - 50);
  const unit = metricUnit(metric, record);
  return (
    <Card
      title="Scalability trend"
      description={`X-axis: ${record.scaleLabel}. Missing points remain unavailable in the table.`}
    >
      <SelectField
        label="Scalability metric"
        value={metric}
        onChange={(event) =>
          setMetric(event.target.value === "throughput" ? "throughput" : "p95")
        }
        options={[
          { value: "p95", label: "P95 latency" },
          { value: "throughput", label: "Throughput" },
        ]}
      />
      {points.length > 0 && (
        <svg
          className="bench-svg"
          viewBox={`0 0 ${width} ${height}`}
          role="img"
          aria-label={`${metricDefinitions[metric][0]} by ${record.scaleLabel}: ${points.map((point) => `${point.size}: ${numeric(point.value)} ${unit}`).join(", ")}`}
        >
          <line
            x1="47"
            x2={width - 47}
            y1={y(0)}
            y2={y(0)}
            className="bench-axis"
          />
          <text x="4" y={y(maxY) + 3}>
            {numeric(maxY)}
          </text>
          <text x="25" y={y(0) + 3}>
            0
          </text>
          {points.length === keys.length && (
            <polyline
              points={points
                .map((point) => `${x(point.size)},${y(point.value)}`)
                .join(" ")}
              className="bench-line"
            />
          )}
          {points.map((point) => (
            <g key={point.id}>
              <circle cx={x(point.size)} cy={y(point.value)} r="4" />
              <text x={x(point.size)} y={height - 8} textAnchor="middle">
                {point.size}
              </text>
            </g>
          ))}
        </svg>
      )}
      <DataTable
        caption="Scalability measurements by workload size"
        columns={[
          { key: "size", header: record.scaleLabel, render: (row) => row.size },
          {
            key: "p95",
            header: "P95 latency (ms)",
            render: (row) => numeric(row.metrics.p95?.value),
          },
          {
            key: "throughput",
            header: `Throughput (${metricUnit("throughput", record)})`,
            render: (row) => numeric(row.metrics.throughput?.value),
          },
        ]}
        rows={keys}
        getRowId={(row) => row.id}
      />
    </Card>
  );
}

export function BenchmarkComparisonTable({
  record,
}: {
  record: BenchmarkRecord;
}) {
  const baseline = record.trials.find((row) => row.id === record.baseline);
  const visible = Object.keys(metricDefinitions) as BenchmarkMetric[];
  const columns: DataColumn<BenchmarkMetric>[] = [
    {
      key: "metric",
      header: "Metric",
      render: (key) =>
        `${metricDefinitions[key][0]} (${metricUnit(key, record)})`,
    },
    ...record.trials.map((trial): DataColumn<BenchmarkMetric> => ({
      key: trial.id,
      header: `${trial.label}${trial.id === baseline?.id ? " · baseline" : ""}`,
      render: (key) => numeric(trial.metrics[key]?.value),
    })),
  ];
  return (
    <Card
      title={
        baseline ? "Baseline comparison" : "Trial and condition comparison"
      }
      description="Comparison stays within the selected benchmark. Select a trial for hardware and condition metadata."
    >
      <DataTable
        caption="Supported metrics and missing measurements"
        rows={visible}
        columns={columns}
        getRowId={(key) => key}
      />
    </Card>
  );
}
