"use client";

import { useState, type FormEvent } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import {
  Button,
  Card,
  EmptyState,
  ErrorState,
  Input,
  SelectField,
  StatusIndicator,
} from "@/components/ui";
import {
  benchmarkRequest,
  type BenchmarkJob,
  type BenchmarkRequest,
} from "@/lib/api/twin-benchmark-contract";
import { digitalTwinApi, TwinApiError } from "@/services/digital-twin-api";
import {
  BenchmarkComparisonTable,
  BenchmarkMetricChart,
  LatencyDistribution,
  ScalabilityTrend,
} from "./benchmark-charts";
import { liveBenchmarkRecord } from "./benchmark-live-record";
import type { BenchmarkMetadata, BenchmarkRecord } from "./benchmark-types";
import archive from "./benchmark-archive.json";
import "./benchmark-visualization.css";

const archivedRecords = archive as BenchmarkRecord[];
const benchmarkFamilies = [
  ...new Set(archivedRecords.map((row) => row.family)),
];
const benchmarkSources = [
  ...new Set(archivedRecords.map((row) => row.provenance)),
];
const readable = (value: string) => value.replaceAll("_", " ");

function exportResult(record: BenchmarkRecord) {
  const blob = new Blob(
    [JSON.stringify({ schema_version: "1.0.0", result: record }, null, 2)],
    { type: "application/json" },
  );
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `sentinelai-benchmark-${record.id}.json`;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function Metadata({ values }: { values: BenchmarkMetadata }) {
  return (
    <dl className="bench-facts">
      {Object.entries(values).map(([name, value]) => (
        <div key={name}>
          <dt>{readable(name)}</dt>
          <dd>
            {value == null
              ? "Unavailable"
              : typeof value === "boolean"
                ? value
                  ? "Yes"
                  : "No"
                : String(value)}
          </dd>
        </div>
      ))}
    </dl>
  );
}

export function BenchmarkDetail({ record }: { record: BenchmarkRecord }) {
  const [trialId, setTrialId] = useState(record.trials[0]?.id ?? "");
  const trial =
    record.trials.find((row) => row.id === trialId) ?? record.trials[0];
  return (
    <div className="bench-stack">
      <Card
        title={record.title}
        description={record.workload}
        action={
          <Button variant="secondary" onClick={() => exportResult(record)}>
            Export benchmark JSON
          </Button>
        }
      >
        <StatusIndicator
          label={record.provenance}
          tone={
            record.provenance === "Measured component" ? "info" : "synthetic"
          }
        />
        <p>
          Source <code>{record.source}</code>
        </p>
        <div className="bench-grid">
          <div>
            <h3>Workload and reproducibility</h3>
            <Metadata values={record.config} />
          </div>
          <div>
            <h3>Recorded conditions</h3>
            <ul>
              {record.trials.map((row) => (
                <li key={row.id}>
                  <strong>{row.label}</strong> · {row.condition}
                </li>
              ))}
            </ul>
          </div>
        </div>
        {record.notes.length > 0 && (
          <details>
            <summary>Measurement limitations</summary>
            <ul>
              {record.notes.map((note) => (
                <li key={note}>{note}</li>
              ))}
            </ul>
          </details>
        )}
        {trial && (
          <div className="bench-trial">
            {record.trials.length > 1 && (
              <SelectField
                label="Trial or condition details"
                value={trial.id}
                options={record.trials.map((row) => ({
                  value: row.id,
                  label: row.label,
                }))}
                onChange={(event) => setTrialId(event.target.value)}
              />
            )}
            <details>
              <summary>Hardware and trial metadata</summary>
              {trial.metadata ? (
                <Metadata values={trial.metadata} />
              ) : (
                <p>
                  The archived aggregate does not include a hardware inventory
                  or per-trial capture.
                </p>
              )}
            </details>
          </div>
        )}
      </Card>
      <div className="bench-grid">
        {trial && <LatencyDistribution trial={trial} />}
        <BenchmarkMetricChart record={record} group="Throughput" />
        <BenchmarkMetricChart record={record} group="Resources" />
        {record.family === "Reliability" ? (
          <BenchmarkMetricChart record={record} group="Recovery" />
        ) : (
          <BenchmarkMetricChart record={record} group="Timing" />
        )}
      </div>
      <ScalabilityTrend record={record} />
      <BenchmarkMetricChart record={record} group="Confidence intervals" />
      <BenchmarkComparisonTable record={record} />
    </div>
  );
}

export function BenchmarkArchive() {
  const [search, setSearch] = useState("");
  const [family, setFamily] = useState("all");
  const [source, setSource] = useState("all");
  const [selectedId, setSelectedId] = useState("exp12");
  const term = search.trim().toLowerCase();
  const rows = archivedRecords.filter(
    (row) =>
      (family === "all" || family === row.family) &&
      (source === "all" || source === row.provenance) &&
      `${row.title} ${row.workload}`.toLowerCase().includes(term),
  );
  const selected = rows.find((row) => row.id === selectedId) ?? rows[0];
  const options = (items: string[]) => [
    { value: "all", label: "All" },
    ...items.map((value) => ({ value, label: value })),
  ];
  return (
    <section className="bench-stack" aria-label="Performance benchmarks">
      <header>
        <h2>Performance benchmarks</h2>
        <p>
          Recorded Cline benchmark results and DeepSeek’s local thread-limit
          study. Synthetic inputs and local measurements do not establish
          production performance.
        </p>
      </header>
      <Card title="Benchmark inventory">
        <div className="bench-grid">
          <Input
            label="Search benchmarks"
            type="search"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
          <SelectField
            label="Benchmark family"
            value={family}
            options={options(benchmarkFamilies)}
            onChange={(event) => setFamily(event.target.value)}
          />
          <SelectField
            label="Measurement provenance"
            value={source}
            options={options(benchmarkSources)}
            onChange={(event) => setSource(event.target.value)}
          />
        </div>
        {selected ? (
          <SelectField
            label="Benchmark record"
            value={selected.id}
            options={rows.map((row) => ({
              value: row.id,
              label: `${row.title} · ${row.provenance}`,
            }))}
            onChange={(event) => setSelectedId(event.target.value)}
          />
        ) : (
          <EmptyState
            title="No benchmarks match"
            description="Change the search or filters."
          />
        )}
      </Card>
      {selected && <BenchmarkDetail key={selected.id} record={selected} />}
    </section>
  );
}

const running = (job?: BenchmarkJob) =>
  job?.status === "queued" || job?.status === "running";
const errorText = (error: unknown) =>
  error instanceof TwinApiError
    ? `${error.message} (${error.code})`
    : "The benchmark request could not be completed.";

function JobDetail({
  scope,
  job,
  request,
  acceptedAt,
}: {
  scope: string;
  job: BenchmarkJob;
  request: BenchmarkRequest;
  acceptedAt: number;
}) {
  const query = useQuery({
    queryKey: ["twin-benchmark", scope, job.job_id],
    queryFn: ({ signal }) => digitalTwinApi.benchmark(job.job_id, signal),
    initialData: job,
    retry: false,
    refetchInterval: (state) =>
      state.state.status !== "error" &&
      running(state.state.data) &&
      Date.now() - acceptedAt < 315_000
        ? 4000
        : false,
  });
  const status = query.data;
  const record =
    !query.isError && status && liveBenchmarkRecord(status, request);
  return (
    <div className="bench-stack">
      <Card
        title="Benchmark job"
        action={
          <Button
            size="sm"
            variant="secondary"
            disabled={query.isFetching}
            onClick={() => void query.refetch()}
          >
            Refresh status
          </Button>
        }
      >
        <p>
          Job <code>{job.job_id}</code>
        </p>
        {status && (
          <StatusIndicator
            tone={status.status === "failed" ? "critical" : "info"}
            label={`Reported status · ${status.status}`}
          />
        )}
        {query.isError && (
          <ErrorState
            title="Benchmark status unavailable"
            description={errorText(query.error)}
          />
        )}
        {!query.isError && status?.status === "failed" && (
          <ErrorState
            title="Benchmark failed"
            description={
              status.error && /^[A-Za-z0-9_.-]{1,80}$/.test(status.error)
                ? `Service error: ${status.error}.`
                : "The Twin service reported a failed benchmark."
            }
          />
        )}
        {!query.isError && status?.status === "completed" && !record && (
          <p>The service returned no compatible measurements.</p>
        )}
        {!query.isError && running(status) && (
          <p>
            Polling checks the service for status changes. The service does not
            report a progress percentage.
          </p>
        )}
      </Card>
      {record && <BenchmarkDetail key={record.id} record={record} />}
    </div>
  );
}

export function TwinBenchmarkRunner({ scope }: { scope?: string }) {
  const [type, setType] = useState("latency");
  const [profile, setProfile] = useState("lightweight");
  const [validation, setValidation] = useState("");
  const submission = useMutation({
    mutationFn: async (request: BenchmarkRequest) => ({
      job: await digitalTwinApi.submitBenchmark(request),
      request,
      acceptedAt: Date.now(),
    }),
    retry: false,
    gcTime: 0,
  });
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!scope || submission.isPending) return;
    const seed = new FormData(event.currentTarget).get("seed");
    const parsed = benchmarkRequest.safeParse({
      benchmark: type,
      profile,
      seed: typeof seed === "string" && seed.trim() ? Number(seed) : NaN,
    });
    setValidation(
      parsed.success
        ? ""
        : "Enter a whole-number seed within the displayed limits.",
    );
    if (parsed.success) submission.mutate(parsed.data);
  }
  return (
    <div className="bench-stack">
      <Card
        title="Run a bounded Twin benchmark"
        description="The service runs fixed local synthetic workloads with its approved limits."
      >
        {scope ? (
          <form onSubmit={submit} className="bench-stack">
            <div className="bench-grid">
              <SelectField
                label="Benchmark type"
                value={type}
                disabled={submission.isPending}
                onChange={(event) => setType(event.target.value)}
                options={[
                  "latency",
                  "memory",
                  "scalability",
                  "reliability",
                ].map((value) => ({ value, label: value }))}
              />
              <SelectField
                label="Benchmark profile"
                value={profile}
                disabled={submission.isPending || type === "reliability"}
                onChange={(event) => setProfile(event.target.value)}
                description={
                  type === "reliability"
                    ? "Reliability uses the fixed suite profile."
                    : undefined
                }
                options={["lightweight", "standard", "extended"].map(
                  (value) => ({ value, label: value }),
                )}
              />
              <Input
                label="Seed"
                name="seed"
                type="number"
                defaultValue="42"
                min={-2147483648}
                max={2147483647}
                step={1}
                required
                disabled={submission.isPending}
              />
            </div>
            {validation && <p role="alert">{validation}</p>}
            <div>
              <Button
                type="submit"
                disabled={submission.isPending}
                loading={submission.isPending}
              >
                Submit benchmark
              </Button>
            </div>
          </form>
        ) : (
          <p>
            Benchmark submission and polling require the verified Twin
            integration. The recorded archive remains available.
          </p>
        )}
        {submission.isError && (
          <ErrorState
            title="Benchmark submission failed"
            description={errorText(submission.error)}
          />
        )}
      </Card>
      {scope && submission.data && (
        <JobDetail
          key={submission.data.job.job_id}
          scope={scope}
          {...submission.data}
        />
      )}
    </div>
  );
}
