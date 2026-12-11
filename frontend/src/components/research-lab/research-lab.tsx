"use client";

import { useState } from "react";
import Link from "next/link";
import {
  Button,
  Card,
  DataTable,
  EmptyState,
  ErrorState,
  Input,
  LoadingSkeleton,
  MetricCard,
  Pagination,
  SelectField,
  StatusIndicator,
  type DataColumn,
} from "@/components/ui";
import { useExperiments } from "@/hooks/use-gateway-queries";
import { useSession } from "@/hooks/use-session";
import { ApiError } from "@/lib/api/api-error";
import { ResearchStatus } from "./experiment-detail";
import type { ExperimentSummary, Question } from "./research-types";
import { ProgressiveBenchmarks } from "@/components/visualization/progressive-benchmarks";
import { useAppStore } from "@/store/app-store";

const columns: DataColumn<ExperimentSummary>[] = [
  {
    key: "name",
    header: "Experiment",
    render: (row) => <Link href={`/research-lab/${row.id}`}>{row.title}</Link>,
  },
  { key: "owner", header: "Source", render: (row) => row.owner },
  { key: "domain", header: "Section", render: (row) => row.domain },
  {
    key: "status",
    header: "Recorded status",
    render: (row) => <ResearchStatus status={row.status} />,
  },
  {
    key: "tags",
    header: "Evidence type",
    render: (row) => row.tags.join(", ") || "Unavailable",
  },
];

const statuses = [
  "proposed",
  "running",
  "completed",
  "failed",
  "blocked",
  "pending integrated",
  "partial",
];
const links = [
  { name: "Baseline training", id: "baseline-cvfold-v2" },
  { name: "Transformer training", id: "transformer-v1" },
  { name: "Hybrid detection and ablations", id: "exp03-individual-vs-hybrid" },
  { name: "Static versus adaptive", id: "exp06-static-vs-adaptive" },
  { name: "Single versus multi-agent", id: "exp07-single-vs-multi-agent" },
  { name: "Graph versus non-graph", id: "exp05-graph-vs-nongraph" },
  { name: "Federated learning", id: "exp08-centralized-vs-federated" },
  { name: "RAG security", id: "rag-citation" },
  { name: "Privacy protection", id: "privacy-redaction" },
  { name: "Multimodal assessment", id: "multimodal-coverage" },
  {
    name: "Performance under resource constraints",
    id: "exp10-resource-constraints",
  },
  { name: "Privacy processing overhead", id: "privacy-overhead" },
];

function Inventory({ experiments }: { experiments: ExperimentSummary[] }) {
  const [search, setSearch] = useState("");
  const [owner, setOwner] = useState("all");
  const savedStatus = useAppStore(
    (store) => store.displayPreferences.researchView,
  );
  const [statusOverride, setStatus] = useState<string>();
  const status = statusOverride ?? savedStatus;
  const [kind, setKind] = useState("all");
  const term = search.trim().toLowerCase();
  const rows = experiments.filter(
    (row) =>
      (owner === "all" || owner === row.owner) &&
      (status === "all" || status === row.status) &&
      (kind === "all" || row.tags.includes(kind)) &&
      `${row.title} ${row.id} ${row.domain}`.toLowerCase().includes(term),
  );
  const options = (values: string[]) => [
    { value: "all", label: "All" },
    ...values.map((value) => ({ value, label: value })),
  ];

  return (
    <Card
      title="Experiment inventory"
      description="Recorded results and confirmed plans from reviewed repository artifacts."
    >
      <div className="lab-controls">
        <Input
          type="search"
          label="Search experiments"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
        <SelectField
          label="Source"
          value={owner}
          options={options([...new Set(experiments.map((row) => row.owner))])}
          onChange={(event) => setOwner(event.target.value)}
        />
        <SelectField
          label="Status"
          value={status}
          options={options(statuses)}
          onChange={(event) => setStatus(event.target.value)}
        />
        <SelectField
          label="Evidence type"
          value={kind}
          options={options([
            ...new Set(experiments.flatMap((row) => row.tags)),
          ])}
          onChange={(event) => setKind(event.target.value)}
        />
      </div>
      {rows.length ? (
        <DataTable
          caption="Experiment catalog with recorded status and evidence type"
          columns={columns}
          rows={rows}
          getRowId={(row) => row.id}
        />
      ) : (
        <EmptyState
          title="No matching recorded entries"
          description="Try different filters. The committed artifacts do not indicate every live run status."
        />
      )}
    </Card>
  );
}

type GatewayRow = NonNullable<
  ReturnType<typeof useExperiments>["data"]
>["data"]["items"][number];
const referenceColumns: DataColumn<GatewayRow>[] = [
  {
    key: "ref",
    header: "Experiment reference",
    render: (row) => <code>{row.experiment_ref}</code>,
  },
  {
    key: "dataset",
    header: "Dataset reference",
    render: (row) => <code>{row.dataset_ref}</code>,
  },
  {
    key: "date",
    header: "Created (UTC)",
    render: (row) => <time dateTime={row.created_at}>{row.created_at}</time>,
  },
];

function GatewayExperiments() {
  const [offset, setOffset] = useState(0);
  const query = useExperiments({ limit: 25, offset, sort: "-created_at" });
  const page = query.data?.data;
  return (
    <Card
      title="Organization experiment references"
      description="The Gateway returns identifiers and timestamps. It publishes no run status, configuration, or result link for these references."
      action={
        <Button
          variant="secondary"
          size="sm"
          disabled={query.isFetching}
          onClick={() => void query.refetch()}
        >
          Refresh references
        </Button>
      }
    >
      {query.isPending && <LoadingSkeleton />}
      {query.isError && (
        <ErrorState
          title="Organization experiment references unavailable"
          description={
            query.error instanceof ApiError
              ? query.error.userMessage
              : "The Gateway could not load the references."
          }
        />
      )}
      {page && (
        <>
          {query.data?.source === "development-mock" && (
            <StatusIndicator label="Mock Gateway response" tone="synthetic" />
          )}
          <DataTable
            caption="Gateway experiment references"
            columns={referenceColumns}
            rows={page.items}
            getRowId={(row) => row.id}
          />
          <Pagination
            offset={page.offset}
            limit={page.limit}
            hasMore={page.has_more}
            onOffsetChange={setOffset}
            label="Experiment references"
          />
        </>
      )}
    </Card>
  );
}

export function ResearchLab({
  experiments,
  questions,
  questionSource,
}: {
  experiments: ExperimentSummary[];
  questions: Question[];
  questionSource: string;
}) {
  const { state } = useSession();
  const session =
    state.status === "authenticated" && state.session?.source === "server"
      ? state.session
      : null;
  return (
    <div className="lab-stack">
      <header>
        <h1>Research Laboratory</h1>
        <p>
          Review recorded experiments, reproduce comparisons, and trace each
          result to its source artifact.
        </p>
      </header>
      <section className="lab-grid" aria-label="Research catalog overview">
        <MetricCard
          label="Catalog entries"
          value={experiments.length}
          detail="Recorded evidence and planned work"
        />
        <MetricCard
          label="Completed entries"
          value={experiments.filter((row) => row.status === "completed").length}
          detail="Includes synthetic, component, and mock evidence"
        />
        <MetricCard
          label="Research questions"
          value={questions.length}
          detail="Qwen’s hypothesis register"
        />
      </section>
      <Inventory experiments={experiments} />
      {session && (
        <GatewayExperiments
          key={`${session.sessionId}:${session.activeOrganizationId}`}
        />
      )}
      <div className="lab-grid">
        <Card title="Model comparisons, ablations, and benchmarks">
          <ul className="lab-link-list">
            {links.map((row) => (
              <li key={row.id}>
                <Link href={`/research-lab/${row.id}`}>{row.name}</Link>
              </li>
            ))}
          </ul>
        </Card>
        <Card title="Dataset inventory">
          <ul>
            <li>
              <Link href="/research-lab/baseline-cvfold-v2">
                DeepSeek synthetic training dataset
              </Link>{" "}
              · recorded version and content hash in run metadata.
            </li>
            <li>
              <Link href="/privacy-center">
                Qwen PII and redaction fixtures
              </Link>{" "}
              · aggregate language and policy results.
            </li>
            <li>
              <Link href="/rag-security">
                Qwen retrieval and citation fixtures
              </Link>{" "}
              · benchmark protocol and retrieval corpus digest.
            </li>
            <li>
              <Link href="/digital-twin">
                Cline fictional enterprise dataset
              </Link>{" "}
              · generator version, seed, license, and content hash.
            </li>
          </ul>
        </Card>
      </div>
      <ProgressiveBenchmarks />
      <Card
        title="Research questions and hypotheses"
        description="Register status is preserved separately from experiment results. A pilot result does not establish confirmatory support."
      >
        <p>
          <code>{questionSource}</code>
        </p>
        <p>
          P means proposed. C means completed at pilot scope. X means pending
          expanded data or an external dependency.
        </p>
        {questions.map((row) => (
          <details key={row.id}>
            <summary>
              {row.id} · {row.title} [{row.register_status}]
            </summary>
            {row.hypotheses.length ? (
              <dl>
                {row.hypotheses.map((item) => (
                  <div key={item.label}>
                    <dt>{item.label}</dt>
                    <dd>{item.text}</dd>
                  </div>
                ))}
              </dl>
            ) : (
              <p>
                The register reserves this question for cross-cutting
                replication and supplies no separate hypothesis pair.
              </p>
            )}
          </details>
        ))}
      </Card>
      <div className="lab-grid">
        <Card title="Research reproducibility">
          <p>
            Open a recorded experiment to inspect the reported seed,
            configuration, software or hardware metadata, source paths, and
            limitations. Use the run-specific commands where published. Quick
            runs and pilot results have different scopes from full protocol
            runs.
          </p>
          <p>
            JSON exports contain only the selected catalog entry and aggregate
            evidence.
          </p>
        </Card>
        <Card
          title="Research manuscript status"
          action={<StatusIndicator label="Draft" tone="warning" />}
        >
          <p>
            Qwen’s Phase 4 completion report records a draft pending integration
            and human review. No publication or peer-review status is recorded
            in the catalog.
          </p>
          <p>
            <code>knowledge_security/research/paper/main.tex</code>
            <br />
            <code>docs/agent_handoffs/PHASE_4_COMPLETION_REPORT.md</code>
          </p>
        </Card>
      </div>
    </div>
  );
}
