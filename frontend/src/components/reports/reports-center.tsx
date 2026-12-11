"use client";

import { useState, type FormEvent } from "react";
import Link from "next/link";
import { useMutation, useQuery } from "@tanstack/react-query";
import {
  Button,
  Card,
  DateRangeSelector,
  EmptyState,
  ErrorState,
  Input,
  LoadingSkeleton,
  SelectField,
  StatusIndicator,
  type DataColumn,
  DataTable,
} from "@/components/ui";
import { useSession } from "@/hooks/use-session";
import { ApiError } from "@/lib/api/api-error";
import { ReportRequestSchema } from "@/lib/api/schemas";
import {
  loadReport,
  requestGatewayReport,
  type ReportRange,
} from "@/services/report-sources";
import type { AuthSession } from "@/types/auth";
import {
  templates,
  type ArchiveIndex,
  type ArchiveOption,
  type ReportSnapshot,
  type ReportTemplate,
} from "./report-catalog";
import { ReportPreview, type ExportAction } from "./report-preview";
import { downloadReport } from "./report-export";
import "./reports.css";

const groups = [...new Set(templates.map((row) => row.group))];
const initialRange = { from: "", to: "" };
const describeError = (error: unknown) =>
  error instanceof ApiError
    ? error.userMessage
    : "The report request could not be completed.";
type HistoryRow = {
  id: string;
  title: string;
  time: string;
  status: string;
  reference: string | null;
};
const historyColumns: DataColumn<HistoryRow>[] = [
  { key: "title", header: "Report", render: (row) => row.title },
  {
    key: "time",
    header: "Recorded (UTC)",
    render: (row) => <time dateTime={row.time}>{row.time}</time>,
  },
  { key: "status", header: "Status", render: (row) => row.status },
  {
    key: "reference",
    header: "Operation",
    render: (row) =>
      row.reference ? <code>{row.reference}</code> : "Browser action",
  },
];

function GenerationRequest({
  onRecord,
}: {
  onRecord: (entry: HistoryRow) => void;
}) {
  const [validation, setValidation] = useState("");
  const request = useMutation({
    mutationFn: (body: Parameters<typeof requestGatewayReport>[0]) =>
      requestGatewayReport(body),
    retry: false,
    gcTime: 0,
    onSuccess: (response) => {
      const status =
        response.source === "development-mock"
          ? "Mock receipt · no report"
          : "Accepted · completion unavailable";
      onRecord({
        id: response.data.operation_id,
        title: "Gateway research report request",
        time: response.receivedAt,
        status,
        reference: response.data.operation_id,
      });
    },
  });
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (request.isPending) return;
    request.reset();
    const fields = new FormData(event.currentTarget);
    const parsed = ReportRequestSchema.safeParse({
      experiment_ref: String(fields.get("experiment_ref") ?? "").trim(),
      evidence_ref: String(fields.get("evidence_ref") ?? "").trim(),
    });
    setValidation(
      parsed.success ? "" : "Enter a valid UUID for each reference.",
    );
    if (parsed.success) request.mutate(parsed.data);
  }
  return (
    <Card
      title="Request a Gateway research report"
      description="The Gateway accepts experiment and evidence references under reports.submit. This form is separate from the browser preview."
    >
      <form className="reports-grid reports-form" onSubmit={submit}>
        <Input
          name="experiment_ref"
          label="Experiment reference UUID"
          autoComplete="off"
          required
          disabled={request.isPending}
        />
        <Input
          name="evidence_ref"
          label="Evidence reference UUID"
          autoComplete="off"
          required
          disabled={request.isPending}
        />
        <div>
          <Button
            type="submit"
            disabled={request.isPending}
            loading={request.isPending}
          >
            Submit report request
          </Button>
        </div>
      </form>
      {validation && <p role="alert">{validation}</p>}
      {request.isError && (
        <ErrorState
          title="Report request was not accepted"
          description={
            request.error instanceof ApiError && request.error.status === 501
              ? "The Gateway has yet to connect a report generation service."
              : describeError(request.error)
          }
        />
      )}
      {request.data && (
        <div role="status">
          <StatusIndicator
            tone="info"
            label={
              request.data.source === "development-mock"
                ? "Mock receipt"
                : "Accepted"
            }
          />
          <p>
            Operation <code>{request.data.data.operation_id}</code>. The
            contract does not return a completed report or publish a status or
            download endpoint.
          </p>
        </div>
      )}
    </Card>
  );
}

type Configuration = {
  sequence: number;
  template: ReportTemplate;
  range: ReportRange;
  archive?: ArchiveOption;
  preparedAt: string;
};

function ReportsWorkspace({
  archive,
  session,
  initialTemplate,
}: {
  archive: ArchiveIndex;
  session: AuthSession | null;
  initialTemplate?: string;
}) {
  const { selectOrganization } = useSession();
  const [group, setGroup] = useState("all");
  const [templateId, setTemplateId] = useState(
    initialTemplate ?? (session ? "security" : "research"),
  );
  const [archiveId, setArchiveId] = useState("");
  const [range, setRange] = useState(initialRange);
  const [applied, setApplied] = useState<Configuration>();
  const [history, setHistory] = useState<HistoryRow[]>([]);
  const [exportError, setExportError] = useState(false);
  const [exportMessage, setExportMessage] = useState("");
  const [switching, setSwitching] = useState(false);
  const [organizationError, setOrganizationError] = useState(false);
  const inventory = templates.filter(
    (row) => group === "all" || group === row.group,
  );
  const template =
    inventory.find((row) => row.id === templateId) ?? inventory[0];
  const options = archive[template.id] ?? [];
  const selectedArchive =
    options.find((row) => row.id === archiveId) ?? options[0];
  const dated = template.mode === "live" && template.id !== "infrastructure";
  const valid = !dated || !range.from || !range.to || range.from <= range.to;
  const query = useQuery({
    queryKey: [
      "gateway",
      "reports-preview",
      session?.sessionId,
      session?.activeOrganizationId,
      applied?.template.id,
      applied?.range,
      applied?.sequence,
    ],
    queryFn: ({ signal }) => {
      if (!session || !applied)
        throw new Error("A verified organization session is required.");
      return loadReport(
        applied.template.id,
        session.activeOrganizationId,
        applied.range,
        signal,
      );
    },
    enabled: Boolean(
      session && !switching && applied?.template.mode === "live",
    ),
    retry: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    staleTime: Infinity,
    gcTime: 0,
  });
  const data =
    applied?.template.mode === "archive"
      ? applied.archive
      : !query.isError
        ? query.data
        : undefined;
  const org = session?.organizations.find(
    (row) => row.organizationId === session.activeOrganizationId,
  );
  const snapshot: ReportSnapshot | undefined =
    applied && data && !switching
      ? {
          ...data,
          title: applied.template.title,
          templateId: applied.template.id,
          generatedAt:
            applied.template.mode === "archive"
              ? applied.preparedAt
              : new Date(query.dataUpdatedAt).toISOString(),
          organization:
            applied.template.mode === "live" && session
              ? {
                  id: session.activeOrganizationId,
                  name: org?.displayName ?? "Verified organization",
                }
              : null,
          reportingPeriod:
            data.period ??
            `${applied.range.from || "Earliest returned"} to ${applied.range.to || "Latest returned"} (UTC)`,
          freshness:
            applied.template.mode === "archive"
              ? "Recorded research snapshot"
              : "Point-in-time Gateway response at the source timestamp",
        }
      : undefined;

  function clearPreview() {
    setApplied(undefined);
    setExportError(false);
    setExportMessage("");
  }
  function addHistory(entry: HistoryRow) {
    setHistory((current) =>
      [entry, ...current.filter((row) => row.id !== entry.id)].slice(0, 30),
    );
  }
  function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (
      !valid ||
      switching ||
      template.mode === "unavailable" ||
      (template.mode === "live" && !session) ||
      (template.mode === "archive" && !selectedArchive)
    )
      return;
    setExportError(false);
    setExportMessage("");
    setApplied((current) => ({
      template,
      range: dated ? range : initialRange,
      preparedAt: new Date().toISOString(),
      archive: template.mode === "archive" ? selectedArchive : undefined,
      sequence: (current?.sequence ?? 0) + 1,
    }));
  }
  async function changeOrganization(organization: string) {
    if (!session || switching || organization === session.activeOrganizationId)
      return;
    setSwitching(true);
    setOrganizationError(false);
    clearPreview();
    try {
      await selectOrganization(organization);
    } catch {
      setOrganizationError(true);
    } finally {
      setSwitching(false);
    }
  }
  function exportSnapshot(action: ExportAction) {
    if (!snapshot || (applied?.template.mode === "live" && !session)) return;
    setExportError(false);
    setExportMessage("");
    try {
      if (action === "print") window.print();
      else downloadReport(snapshot, action);
      const message =
        action === "print"
          ? "Print dialog opened"
          : `${action.toUpperCase()} export prepared`;
      setExportMessage(message);
      addHistory({
        id: crypto.randomUUID(),
        title: snapshot.title,
        time: new Date().toISOString(),
        status: message,
        reference: null,
      });
    } catch {
      setExportError(true);
    }
  }

  const canPreview =
    template.mode === "archive"
      ? Boolean(selectedArchive)
      : template.mode === "live" && Boolean(session);
  return (
    <div className="reports-stack">
      <header>
        <h1>Reports and exports</h1>
        <p>
          Prepare a snapshot from authorized Gateway metadata or recorded
          research. Each preview identifies its source, scope, and limitations.
        </p>
      </header>
      <Card title="Report inventory">
        <SelectField
          label="Report category"
          value={group}
          options={[
            { value: "all", label: "All categories" },
            ...groups.map((value) => ({ value, label: value })),
          ]}
          onChange={(event) => {
            setGroup(event.target.value);
            clearPreview();
          }}
        />
        <div className="reports-grid reports-inventory">
          {inventory.map((row) => (
            <button
              className="report-choice"
              type="button"
              aria-pressed={row.id === template.id}
              key={row.id}
              onClick={() => {
                setTemplateId(row.id);
                setArchiveId("");
                clearPreview();
              }}
            >
              <strong>{row.title}</strong>
              <span>
                {row.group} ·{" "}
                {row.mode === "live"
                  ? "Gateway data"
                  : row.mode === "archive"
                    ? "Research archive"
                    : "Unavailable"}
              </span>
            </button>
          ))}
        </div>
      </Card>
      <Card title="Configure report" description={template.title}>
        <p>
          {template.note}{" "}
          <Link href={template.path}>Open source dashboard</Link>
        </p>
        {template.mode === "unavailable" && (
          <EmptyState
            title="Preview unavailable"
            description="This template has no published operational report source or supported archive."
          />
        )}
        <form className="reports-stack" onSubmit={apply}>
          {session && template.mode === "live" && (
            <SelectField
              label="Organization"
              value={session.activeOrganizationId}
              options={session.organizations.map((row) => ({
                value: row.organizationId,
                label: row.displayName,
              }))}
              onChange={(event) => void changeOrganization(event.target.value)}
              disabled={switching || session.organizations.length < 2}
            />
          )}
          {organizationError && (
            <p role="alert">
              The server did not confirm the organization change.
            </p>
          )}
          {dated && session && (
            <DateRangeSelector
              label="Reporting period (UTC)"
              from={range.from}
              to={range.to}
              onChange={(value) => {
                setRange(value);
                clearPreview();
              }}
            />
          )}
          {template.mode === "archive" && selectedArchive && (
            <SelectField
              label="Recorded study or metric"
              value={selectedArchive.id}
              options={options.map((row) => ({
                value: row.id,
                label: row.label,
              }))}
              onChange={(event) => {
                setArchiveId(event.target.value);
                clearPreview();
              }}
            />
          )}
          {!canPreview && template.mode === "live" && (
            <p>
              A verified server session is required for organization reports.
            </p>
          )}
          {canPreview && (
            <div>
              <Button
                type="submit"
                disabled={
                  !valid || switching || (Boolean(applied) && query.isFetching)
                }
              >
                Generate preview
              </Button>
            </div>
          )}
        </form>
      </Card>
      {applied?.template.mode === "live" && query.isPending && !switching && (
        <div role="status">
          <span className="sr-only">Loading report data</span>
          <LoadingSkeleton />
        </div>
      )}
      {applied?.template.mode === "live" && query.isError && (
        <ErrorState
          title="Report preview unavailable"
          description={describeError(query.error)}
        />
      )}
      {snapshot && (
        <ReportPreview report={snapshot} onExport={exportSnapshot} />
      )}
      {exportError && (
        <ErrorState
          title="Export could not be prepared"
          description="The browser could not prepare that format. The report preview is still available."
        />
      )}
      {exportMessage && <p role="status">{exportMessage}.</p>}
      {session && !switching && <GenerationRequest onRecord={addHistory} />}
      <Card
        title="Report history"
        description="Recent requests and export actions from this page session. The Gateway publishes no historical report collection, status polling, or download endpoint."
      >
        {history.length ? (
          <DataTable
            caption="Current page session report activity"
            columns={historyColumns}
            rows={history}
            getRowId={(row) => row.id}
          />
        ) : (
          <EmptyState
            title="No reports requested or exported in this page session"
            description="Generate a preview or submit approved Gateway references to record an action here."
          />
        )}
      </Card>
    </div>
  );
}

export function ReportsCenter({
  archive,
  initialTemplate,
}: {
  archive: ArchiveIndex;
  initialTemplate?: string;
}) {
  const { state } = useSession();
  const session =
    state.status === "authenticated" && state.session?.source === "server"
      ? state.session
      : null;
  return (
    <ReportsWorkspace
      key={`${session ? `${session.sessionId}:${session.activeOrganizationId}` : "archive"}:${initialTemplate ?? ""}`}
      archive={archive}
      session={session}
      initialTemplate={initialTemplate}
    />
  );
}
