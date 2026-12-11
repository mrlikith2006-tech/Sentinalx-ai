"use client";

import { useState, type FormEvent } from "react";
import { useMutation } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { z } from "zod";
import { useSession } from "@/hooks/use-session";
import { gatewayServices } from "@/services/gateway-api";
import { ApiError } from "@/lib/api/api-error";
import { ExplanationRequestSchema } from "@/lib/api/schemas";
import {
  Button,
  Card,
  DataTable,
  EmptyState,
  ErrorState,
  Input,
  SelectField,
  StatusIndicator,
  type DataColumn,
} from "@/components/ui";
import { DistributionChart } from "@/components/dashboard/dashboard-visuals";
import type { Explanation } from "./explanation-contract";
import {
  ExplanationView,
  formatTime,
  kindLabels,
  methodName,
  numberText,
  percent,
} from "./explanation-view";
import study from "./research-measurements.json";
import "./explainable-ai.css";

function RequestExplanation() {
  const [validation, setValidation] = useState("");
  const operation = useMutation({
    mutationFn: (request: z.infer<typeof ExplanationRequestSchema>) =>
      gatewayServices.explainability.explain(request),
    retry: false,
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (operation.isPending) return;
    operation.reset();
    const fields = new FormData(event.currentTarget);
    const request = ExplanationRequestSchema.safeParse({
      evidence_ref: String(fields.get("evidence_ref") ?? "").trim(),
      decision_id: String(fields.get("decision_id") ?? "").trim(),
    });
    setValidation(
      request.success ? "" : "Both references must be valid UUIDs.",
    );
    if (request.success) operation.mutate(request.data);
  }

  return (
    <Card
      title="Request an organization explanation"
      description="The Gateway checks access to both references."
    >
      <form className="xai-request" onSubmit={submit}>
        <Input
          name="evidence_ref"
          label="Evidence reference UUID"
          autoComplete="off"
          required
        />
        <Input
          name="decision_id"
          label="Decision reference UUID"
          autoComplete="off"
          required
        />
        <Button
          type="submit"
          loading={operation.isPending}
          disabled={operation.isPending}
        >
          Submit references
        </Button>
      </form>
      {validation && <p role="alert">{validation}</p>}
      {operation.isError && (
        <ErrorState
          title="Explanation request failed"
          description={
            operation.error instanceof ApiError
              ? operation.error.userMessage
              : "The request could not be completed."
          }
        />
      )}
      {operation.data && (
        <p role="status">
          Request accepted. Operation{" "}
          <code>{operation.data.data.operation_id}</code>. The receipt does not
          include an explanation.
        </p>
      )}
    </Card>
  );
}

type StudyRow = (typeof study.local)[number];
const studyColumns: DataColumn<StudyRow>[] = [
  {
    key: "model",
    header: "Model / version",
    render: (row) => `${row.model} / ${row.version}`,
  },
  { key: "method", header: "Method", render: (row) => row.method },
  {
    key: "stability",
    header: "Stability (ρ)",
    render: (row) => numberText(row.stability),
  },
  {
    key: "agreement",
    header: "Top-k agreement",
    render: (row) => numberText(row.agreement),
  },
  {
    key: "fidelity",
    header: "Deletion fidelity ratio",
    render: (row) => numberText(row.fidelity),
  },
  {
    key: "additivity",
    header: "Additivity residual ratio",
    render: (row) => numberText(row.additivity),
  },
  {
    key: "latency",
    header: "Mean cost (ms)",
    render: (row) => numberText(row.latency),
  },
];

function ResearchMeasurements() {
  const [scope, setScope] = useState<"local" | "global">("local");
  return (
    <Card
      title="Research evaluation"
      description="Measured on synthetic models in DeepSeek’s committed Explainable AI v1 study."
    >
      <p>
        Run <code>{study.run_id}</code>. Stability measures ranking agreement
        under resampling. Top-k agreement compares rankings with exact Shapley.
        Deletion fidelity compares removal of top-ranked features with random
        removal. Cost is host-dependent wall-clock time.
      </p>
      <SelectField
        label="Measurement family"
        value={scope}
        options={[
          { value: "local", label: "Local attribution" },
          { value: "global", label: "Global importance" },
        ]}
        onChange={(event) =>
          setScope(event.target.value === "global" ? "global" : "local")
        }
      />
      <DataTable
        caption={
          scope === "local"
            ? "Measured local explanation methods"
            : "Measured global explanation methods"
        }
        columns={
          scope === "local"
            ? studyColumns
            : studyColumns.filter((column) => column.key !== "additivity")
        }
        rows={study[scope]}
        getRowId={(row) => `${row.model}:${row.version}:${row.method}`}
      />
      <details>
        <summary>Study limitations and reproducibility</summary>
        <p>
          Source <code>ml_engine/docs/reports/explainable_ai_v1/run.json</code>.
        </p>
        <p>
          Digest <code>{study.reproducibility_digest}</code>
        </p>
        <ul>
          {study.limitations.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      </details>
    </Card>
  );
}

function exportPreview(record: Explanation) {
  const url = URL.createObjectURL(
    new Blob(
      [
        JSON.stringify(
          {
            source: "synthetic_development_fixture",
            export_format_version: "1.0",
            exported_view: record,
          },
          null,
          2,
        ),
      ],
      { type: "application/json" },
    ),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = `sentinelai-synthetic-explanation-${record.explanation_id}.json`;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function Comparison({
  records,
  selected,
}: {
  records: Explanation[];
  selected: Explanation;
}) {
  const [comparisonId, setComparisonId] = useState("");
  const candidates = records.filter(
    (record) => record.explanation_id !== selected.explanation_id,
  );
  const other = candidates.find(
    (record) => record.explanation_id === comparisonId,
  );
  const comparableEvidence = other?.kind === selected.kind;
  const keyFor = (row: Explanation["evidence"][number]) =>
    `${row.kind}:${row.label}`;
  const firstEvidence = new Map(
    selected.evidence.map((row) => [keyFor(row), row]),
  );
  const otherEvidence = new Map(
    other?.evidence.map((row) => [keyFor(row), row]),
  );
  const factorKeys = [
    ...new Set([...firstEvidence.keys(), ...otherEvidence.keys()]),
  ];
  const contribution = (row?: Explanation["evidence"][number]) =>
    row?.available ? numberText(row.contribution) : "Unavailable";
  return (
    <Card
      title="Compare explanations"
      description="Review methods and evidence side by side. Attribution scales can differ across models, baselines and methods."
    >
      <SelectField
        label="Compare selected explanation with"
        value={other?.explanation_id ?? ""}
        onChange={(event) => setComparisonId(event.target.value)}
        options={candidates.map((record) => ({
          value: record.explanation_id,
          label: `${record.subject_id} · ${methodName(record)}`,
        }))}
      />
      {other && (
        <div className="xai-table-scroll">
          <table>
            <caption>Comparison of two synthetic explanations</caption>
            <thead>
              <tr>
                <th scope="col">Measure</th>
                <th scope="col">{selected.subject_id}</th>
                <th scope="col">{other.subject_id}</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">Method</th>
                <td>{methodName(selected)}</td>
                <td>{methodName(other)}</td>
              </tr>
              <tr>
                <th scope="row">Model / version</th>
                <td>
                  {selected.model.model_id ?? "Unavailable"} /{" "}
                  {selected.model.model_version ?? "Unavailable"}
                </td>
                <td>
                  {other.model.model_id ?? "Unavailable"} /{" "}
                  {other.model.model_version ?? "Unavailable"}
                </td>
              </tr>
              <tr>
                <th scope="row">Confidence</th>
                <td>{percent(selected.confidence.value)}</td>
                <td>{percent(other.confidence.value)}</td>
              </tr>
              <tr>
                <th scope="row">Coverage</th>
                <td>{percent(selected.confidence.coverage)}</td>
                <td>{percent(other.confidence.coverage)}</td>
              </tr>
              {comparableEvidence &&
                factorKeys.map((key) => (
                  <tr key={key}>
                    <th scope="row">
                      {
                        (firstEvidence.get(key) ?? otherEvidence.get(key))
                          ?.label
                      }
                    </th>
                    <td>{contribution(firstEvidence.get(key))}</td>
                    <td>{contribution(otherEvidence.get(key))}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function SyntheticPreview({ records }: { records: Explanation[] }) {
  const [filter, setFilter] = useState("all");
  const [selectedId, setSelectedId] = useState("");
  const history = records
    .filter((record) => filter === "all" || record.kind === filter)
    .sort((a, b) => Date.parse(b.generated_at) - Date.parse(a.generated_at));
  const selected =
    history.find((record) => record.explanation_id === selectedId) ??
    history[0];
  const distribution = (["low", "moderate", "high"] as const).map((tier) => ({
    label: tier,
    value: history.filter((record) => record.confidence.tier === tier).length,
    tone: "info" as const,
  }));
  const historyColumns: DataColumn<Explanation>[] = [
    {
      key: "time",
      header: "Generated (UTC)",
      render: (record) => (
        <time dateTime={record.generated_at}>
          {formatTime(record.generated_at)}
        </time>
      ),
    },
    {
      key: "subject",
      header: "Subject",
      render: (record) => record.subject_id,
    },
    {
      key: "kind",
      header: "Explanation family",
      render: (record) => kindLabels[record.kind],
    },
    { key: "method", header: "Method", render: methodName },
    {
      key: "availability",
      header: "Status",
      render: (record) => (record.state.degraded ? "Degraded" : "Available"),
    },
    {
      key: "view",
      header: "View",
      render: (record) => (
        <Button
          variant="secondary"
          size="sm"
          aria-label={`View ${record.subject_id}, ${methodName(record)}`}
          aria-pressed={record.explanation_id === selected?.explanation_id}
          onClick={() => setSelectedId(record.explanation_id)}
        >
          {record.explanation_id === selected?.explanation_id
            ? "Selected"
            : "View"}
        </Button>
      ),
    },
  ];

  return (
    <section className="xai-preview" aria-labelledby="xai-preview-title">
      <h2 id="xai-preview-title">Synthetic development preview</h2>
      <p>
        DeepSeek’s explainer generated these fixtures from simulated evidence.
        They contain no organizational findings.
      </p>
      <div className="xai-split">
        <Card
          title="Explanation history"
          description="Generated fixture records ordered by time."
        >
          <SelectField
            label="Explanation family"
            value={filter}
            onChange={(event) => setFilter(event.target.value)}
            options={[
              { value: "all", label: "All families" },
              ...[...new Set(records.map((record) => record.kind))].map(
                (kind) => ({ value: kind, label: kindLabels[kind] }),
              ),
            ]}
          />
          <DataTable
            caption="Synthetic explanation history"
            columns={historyColumns}
            rows={history}
            getRowId={(record) => record.explanation_id}
          />
        </Card>
        <Card
          title="Confidence distribution"
          description="Service-reported confidence tiers in the selected fixture family."
        >
          <DistributionChart
            items={distribution}
            scopeNote="Synthetic explanations only. Confidence is a review heuristic."
          />
        </Card>
      </div>
      {selected && (
        <>
          <section className="xai-preview" aria-labelledby="xai-selected-title">
            <div className="xai-heading">
              <h2 id="xai-selected-title">Selected explanation</h2>
              <Button
                variant="secondary"
                leadingIcon={<Download size={16} aria-hidden="true" />}
                onClick={() => exportPreview(selected)}
              >
                Export synthetic JSON
              </Button>
            </div>
            <ExplanationView record={selected} />
          </section>
          <Comparison records={records} selected={selected} />
        </>
      )}
    </section>
  );
}

export function ExplainableAiDashboard({
  previewRecords,
  previewInvalid,
}: {
  previewRecords?: Explanation[];
  previewInvalid: boolean;
}) {
  const { state } = useSession();
  const [showPreview, setShowPreview] = useState(false);
  const serverSession =
    state.status === "authenticated" && state.session?.source === "server"
      ? state.session
      : null;
  return (
    <div className="xai-dashboard">
      <header className="xai-heading">
        <div>
          <h1>Explainable AI</h1>
          <p>
            Review how evidence contributed to model outputs. Statistical
            attribution describes associations. Authorization is evaluated
            separately.
          </p>
        </div>
      </header>
      <Card
        title="Organization explanation availability"
        action={<StatusIndicator label="Results unavailable" tone="unknown" />}
      >
        <EmptyState
          title="Organization explanation history is unavailable"
          description="The Gateway supports reference submission. A completed-result or history endpoint has yet to be published, so organization explanations, comparisons and exports are unavailable here."
        />
      </Card>
      {serverSession && (
        <RequestExplanation
          key={`${serverSession.sessionId}:${serverSession.activeOrganizationId}`}
        />
      )}
      {process.env.NODE_ENV === "development" && (
        <>
          <div>
            <Button
              variant="secondary"
              aria-expanded={showPreview}
              onClick={() => setShowPreview((value) => !value)}
            >
              {showPreview
                ? "Hide synthetic preview"
                : "Open synthetic preview"}
            </Button>
          </div>
          {showPreview && previewRecords && (
            <SyntheticPreview records={previewRecords} />
          )}
          {showPreview && previewInvalid && (
            <ErrorState
              title="Preview unavailable"
              description="The fixture uses an unsupported explanation schema or method version."
            />
          )}
        </>
      )}
      <ResearchMeasurements />
    </div>
  );
}
