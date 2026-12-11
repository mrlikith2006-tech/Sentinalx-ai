"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import {
  ArrowUpRight,
  Download,
  Info,
  RefreshCw,
  Scale,
  ShieldAlert,
} from "lucide-react";
import { useSession } from "@/hooks/use-session";
import {
  useQueryFreshness,
  useRiskAssessments,
} from "@/hooks/use-gateway-queries";
import {
  countByDay,
  isValidDateRange,
  isWithinDateRange,
  startDateToSince,
  type DistributionItem,
  type RiskAssessment,
} from "@/components/dashboard/metrics";
import {
  DashboardFreshness,
  DataUnavailable,
  DistributionChart,
  TrendChart,
} from "@/components/dashboard/dashboard-visuals";
import { ModelConfidenceIndicator } from "@/components/security/indicators";
import {
  Button,
  Card,
  DataTable,
  DateRangeSelector,
  Dialog,
  EmptyState,
  ErrorState,
  LoadingSkeleton,
  MetricCard,
  Pagination,
  SearchField,
  StatusIndicator,
  type DataColumn,
} from "@/components/ui";

const PAGE_SIZE = 50;
const CATEGORIES = ["LOW", "MEDIUM", "HIGH", "CRITICAL", "UNKNOWN"] as const;
const FACTORS = [
  "threat",
  "behavior",
  "graph",
  "privacy",
  "rag_integrity",
  "agent_trust",
] as const;
type RiskFactorName = (typeof FACTORS)[number];
type RiskAgentSummary = {
  agentRef: string;
  count: number;
  latest: RiskAssessment;
};

function displayedCategory(
  assessment: RiskAssessment,
): (typeof CATEGORIES)[number] {
  return assessment.explanation.score === null
    ? "UNKNOWN"
    : assessment.explanation.category;
}

const factorLabels: Record<RiskFactorName, string> = {
  threat: "Threat detection",
  behavior: "Behavioral anomaly",
  graph: "Graph risk",
  privacy: "Privacy risk",
  rag_integrity: "RAG integrity",
  agent_trust: "Agent trust",
};
const categoryTones: Record<
  (typeof CATEGORIES)[number],
  "success" | "warning" | "critical" | "unknown"
> = {
  LOW: "success",
  MEDIUM: "warning",
  HIGH: "critical",
  CRITICAL: "critical",
  UNKNOWN: "unknown",
};
const attributionStatusLabel: Record<string, string> = {
  used: "Used in score",
  missing: "Missing",
  unavailable: "Unavailable",
  stale: "Stale",
  future: "Future-dated",
  zero_confidence: "Zero confidence",
};

function percent(value: number | null | undefined, digits = 1): string {
  return value === null || value === undefined || !Number.isFinite(value)
    ? "Unavailable"
    : `${(value * 100).toFixed(digits)}%`;
}

function utc(timestamp: string): string {
  return new Date(timestamp)
    .toISOString()
    .replace("T", " ")
    .replace(".000Z", " UTC");
}

function RiskCategoryBadge({
  category,
}: {
  category: (typeof CATEGORIES)[number];
}) {
  return <StatusIndicator label={category} tone={categoryTones[category]} />;
}

function normalizeForRisk(value: number | null | undefined): string {
  return value === null || value === undefined ? "Not usable" : percent(value);
}

function sourceValue(
  assessment: RiskAssessment,
  factor: RiskFactorName,
): string {
  const observation = assessment.signals[factor];
  if (!observation) return "No signal reported";
  if (!observation.available) return "Reported unavailable";
  if (observation.value === null || observation.value === undefined)
    return "Value unavailable";
  return `${observation.value}${observation.scale === "percent" ? "%" : " (unit)"}`;
}

function FactorContributionChart({
  assessment,
}: {
  assessment: RiskAssessment;
}) {
  const rows = assessment.explanation.factors;
  const hasContributions =
    assessment.explanation.score !== null &&
    rows.some(
      (factor) =>
        factor.contribution !== null && factor.contribution !== undefined,
    );
  if (!hasContributions)
    return (
      <DataUnavailable
        title="Factor contribution unavailable"
        detail="No numeric aggregate score or factor contributions were returned for this assessment."
      />
    );
  const contributions = rows.map((factor) => ({
    factor,
    value: factor.contribution ?? 0,
  }));
  const max = Math.max(0.01, ...contributions.map((item) => item.value));
  const total = contributions.reduce((sum, item) => sum + item.value, 0);
  const summary = contributions
    .map(
      ({ factor }) =>
        `${factorLabels[factor.factor as RiskFactorName] ?? factor.factor}: ${percent(factor.contribution)}`,
    )
    .join("; ");
  return (
    <div
      className="risk-factor-chart"
      role="img"
      aria-label={`Risk score factor contributions for assessment ${assessment.assessment_id}. ${summary}`}
    >
      {contributions.map(({ factor, value }) => (
        <div className="risk-factor-row" key={factor.factor}>
          <span>
            {factorLabels[factor.factor as RiskFactorName] ?? factor.factor}
          </span>
          <div className="risk-factor-track" aria-hidden="true">
            <span
              style={{
                width: `${factor.contribution === null || factor.contribution === undefined ? 0 : Math.max(2, (value / max) * 100)}%`,
              }}
            />
          </div>
          <strong>
            {factor.contribution === null || factor.contribution === undefined
              ? "—"
              : percent(factor.contribution)}
          </strong>
        </div>
      ))}
      <p className="risk-chart-summary">
        Contribution total: {percent(total, 2)}. Values are returned
        risk-weighted contributions, not causal importance or independent
        feature importance.
      </p>
      <p className="sr-only">Chart summary: {summary}</p>
    </div>
  );
}

function SignalTable({ assessment }: { assessment: RiskAssessment }) {
  const byFactor = new Map(
    assessment.explanation.factors.map((item) => [item.factor, item]),
  );
  const rows = FACTORS.map((factor) => {
    const attribution = byFactor.get(factor);
    const observation = assessment.signals[factor];
    const status =
      attribution?.status ??
      (observation
        ? observation.available
          ? "status unavailable"
          : "unavailable"
        : "missing");
    return { factor, observation, attribution, status };
  });
  const columns: readonly DataColumn<(typeof rows)[number]>[] = [
    {
      key: "factor",
      header: "Signal",
      render: (row) => <strong>{factorLabels[row.factor]}</strong>,
    },
    {
      key: "status",
      header: "Status",
      render: (row) => (
        <span
          className={`risk-factor-status risk-factor-status-${row.status.replaceAll("_", "-")}`}
        >
          {attributionStatusLabel[row.status] ?? row.status}
        </span>
      ),
    },
    {
      key: "source",
      header: "Reported input",
      render: (row) => sourceValue(assessment, row.factor),
    },
    {
      key: "normalized",
      header: "Risk-normalized",
      render: (row) => normalizeForRisk(row.attribution?.normalized_risk),
    },
    {
      key: "confidence",
      header: "Signal confidence",
      render: (row) =>
        row.observation?.available &&
        row.observation.confidence !== null &&
        row.observation.confidence !== undefined
          ? percent(row.observation.confidence)
          : "Unavailable",
    },
    {
      key: "observed_at",
      header: "Observed at",
      render: (row) =>
        row.observation?.available && row.observation.observed_at
          ? utc(row.observation.observed_at)
          : "Unavailable",
    },
  ];
  return (
    <DataTable
      caption="Risk factor observation values, freshness status and effective normalized attribution"
      columns={columns}
      rows={rows}
      getRowId={(row) => row.factor}
    />
  );
}

function RiskDetailDrawer({
  assessment,
  open,
  onOpenChange,
}: {
  assessment?: RiskAssessment;
  open: boolean;
  onOpenChange(open: boolean): void;
}) {
  const explanation = assessment?.explanation;
  const displayedCategory =
    explanation?.score === null
      ? "UNKNOWN"
      : (explanation?.category ?? "UNKNOWN");
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="Risk assessment details"
      description={
        assessment
          ? `Assessment ${assessment.assessment_id} · organization ${assessment.context.organization_id}`
          : "Assessment details"
      }
      className="risk-detail-dialog"
    >
      {assessment && (
        <div className="risk-detail-content">
          <div className="risk-detail-heading">
            <div>
              <RiskCategoryBadge category={displayedCategory} />
              <strong>
                {explanation?.score === null
                  ? "Score unavailable"
                  : percent(explanation?.score)}
              </strong>
            </div>
            <time dateTime={assessment.assessed_at}>
              {utc(assessment.assessed_at)}
            </time>
          </div>
          {explanation?.score === null &&
            explanation.category !== "UNKNOWN" && (
              <p className="risk-inline-note" role="status">
                The response has a null score but category{" "}
                {explanation.category}. Displayed as UNKNOWN because a missing
                score is not evidence of low risk.
              </p>
            )}
          <div className="risk-detail-stat-grid">
            <div>
              <span>Evidence coverage</span>
              <strong>{percent(explanation?.coverage)}</strong>
              <small>
                Weighted usable evidence / configured total weight; not model
                confidence.
              </small>
            </div>
            <div>
              <span>Model confidence</span>
              <ModelConfidenceIndicator confidence={null} />
              <small>
                No aggregate confidence interval is present in this contract.
              </small>
            </div>
            <div>
              <span>Risk configuration</span>
              <strong>
                {assessment.config.version === undefined
                  ? "Unavailable"
                  : `v${assessment.config.version}`}
              </strong>
              <small>Configuration captured for this assessment.</small>
            </div>
          </div>
          <Card
            title="Risk factor contributions"
            description="Returned attribution terms for this score"
          >
            <FactorContributionChart assessment={assessment} />
          </Card>
          <Card
            title="Evidence signals"
            description="Observed inputs and effective status from the assessment report"
          >
            <SignalTable assessment={assessment} />
          </Card>
          <Card
            title="Risk and authorization are separate"
            description="An estimated risk result is evidence for a separate policy process."
          >
            <div className="risk-separation-note">
              <ShieldAlert size={16} aria-hidden="true" />
              <p>
                This risk assessment contains no allow, deny or approval
                outcome. The Gateway authorization decision is independently
                evaluated. Review <Link href="/zero-trust">Zero Trust</Link> or{" "}
                <Link href="/threat-monitoring">Threat Monitoring</Link> for
                their separate records. A LOW category does not grant access,
                and a high category does not itself deny a request.
              </p>
            </div>
          </Card>
          <Card title="Assessment references">
            <dl className="risk-reference-list">
              <div>
                <dt>Agent reference</dt>
                <dd>
                  <code>{assessment.context.agent_ref}</code>
                </dd>
              </div>
              <div>
                <dt>Request reference</dt>
                <dd>
                  <code>{assessment.context.request_id}</code>
                </dd>
              </div>
              <div>
                <dt>Decision reference</dt>
                <dd>
                  <code>{assessment.context.decision_id}</code>{" "}
                  <span>(reference only; no outcome in this payload)</span>
                </dd>
              </div>
              <div>
                <dt>Review reference</dt>
                <dd>
                  {assessment.review_ref ? (
                    <code>{assessment.review_ref}</code>
                  ) : (
                    "No review reference returned"
                  )}
                </dd>
              </div>
            </dl>
          </Card>
        </div>
      )}
    </Dialog>
  );
}

export function RiskAnalysisDashboard() {
  const { state } = useSession();
  const serverSession =
    state.status === "authenticated" && state.session?.source === "server";
  const [offset, setOffset] = useState(0);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [category, setCategory] = useState("all");
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<RiskAssessment>();
  const [compareLeft, setCompareLeft] = useState("");
  const [compareRight, setCompareRight] = useState("");
  const since = startDateToSince(from);
  const query = useRiskAssessments({
    limit: PAGE_SIZE,
    offset,
    sort: "-created_at",
    ...(since ? { since } : {}),
  });
  const page = query.data?.data;
  const boundsValid = isValidDateRange({ startDate: from, endDate: to });
  const allRecords = useMemo(() => page?.items ?? [], [page]);
  const dateRecords = useMemo(
    () =>
      allRecords.filter((item) =>
        isWithinDateRange(item.assessed_at, { startDate: from, endDate: to }),
      ),
    [allRecords, from, to],
  );
  const categoryRecords = useMemo(
    () =>
      category === "all"
        ? dateRecords
        : dateRecords.filter((item) => displayedCategory(item) === category),
    [category, dateRecords],
  );
  const normalizedSearch = search.trim().toLowerCase();
  const visibleRecords = useMemo(
    () =>
      categoryRecords.filter(
        (item) =>
          !normalizedSearch ||
          [
            item.assessment_id,
            item.context.agent_ref,
            item.context.request_id,
            item.context.decision_id,
          ].some((field) => field.toLowerCase().includes(normalizedSearch)),
      ),
    [categoryRecords, normalizedSearch],
  );
  const distribution = useMemo(() => {
    const counts = new Map<(typeof CATEGORIES)[number], number>();
    for (const item of dateRecords) {
      const key = displayedCategory(item);
      counts.set(key, (counts.get(key) ?? 0) + 1);
    }
    const tones: Record<(typeof CATEGORIES)[number], DistributionItem["tone"]> =
      {
        LOW: "success",
        MEDIUM: "warning",
        HIGH: "critical",
        CRITICAL: "critical",
        UNKNOWN: "unknown",
      };
    return CATEGORIES.map((key) => ({
      label: key,
      value: counts.get(key) ?? 0,
      tone: tones[key],
    }));
  }, [dateRecords]);
  const trend = useMemo(
    () =>
      countByDay(dateRecords, (item) => item.assessed_at, {
        startDate: from,
        endDate: to,
      }),
    [dateRecords, from, to],
  );
  const unknownCount = dateRecords.filter(
    (item) => displayedCategory(item) === "UNKNOWN",
  ).length;
  const knownScores = dateRecords
    .map((item) => item.explanation.score)
    .filter((score): score is number => score !== null);
  const meanCoverage = dateRecords.length
    ? dateRecords.reduce((sum, item) => sum + item.explanation.coverage, 0) /
      dateRecords.length
    : null;
  const incompleteCount = dateRecords.filter((item) =>
    item.explanation.factors.some((factor) => factor.status !== "used"),
  ).length;
  const lowerBound = Boolean(page?.has_more);
  const countLabel = page
    ? `${dateRecords.length}${lowerBound ? "+" : ""}`
    : query.isLoading
      ? "Loading"
      : "Unavailable";
  const freshness = useQueryFreshness(query);
  const freshAssessment = query.dataUpdatedAt > 0 ? allRecords[0] : undefined;
  const filteredRows = visibleRecords;
  const agentSummaries = useMemo(() => {
    const grouped = new Map<string, RiskAgentSummary>();
    for (const assessment of visibleRecords) {
      const current = grouped.get(assessment.context.agent_ref);
      if (!current)
        grouped.set(assessment.context.agent_ref, {
          agentRef: assessment.context.agent_ref,
          count: 1,
          latest: assessment,
        });
      else
        grouped.set(assessment.context.agent_ref, {
          ...current,
          count: current.count + 1,
          latest:
            assessment.assessed_at > current.latest.assessed_at
              ? assessment
              : current.latest,
        });
    }
    return [...grouped.values()].sort((a, b) =>
      b.latest.assessed_at.localeCompare(a.latest.assessed_at),
    );
  }, [visibleRecords]);
  const comparisonLeft =
    visibleRecords.find((item) => item.assessment_id === compareLeft) ??
    visibleRecords[0];
  const comparisonRight =
    visibleRecords.find((item) => item.assessment_id === compareRight) ??
    visibleRecords[1];
  const comparisonDelta =
    comparisonLeft?.explanation.score !== null &&
    comparisonLeft?.explanation.score !== undefined &&
    comparisonRight?.explanation.score !== null &&
    comparisonRight?.explanation.score !== undefined
      ? comparisonRight.explanation.score - comparisonLeft.explanation.score
      : null;
  const focusAssessment = visibleRecords[0];
  const pageSource = query.data?.source ?? "unknown";

  const riskColumns: readonly DataColumn<RiskAssessment>[] = [
    {
      key: "assessed_at",
      header: "Assessed (UTC)",
      render: (item) => (
        <time dateTime={item.assessed_at}>{utc(item.assessed_at)}</time>
      ),
    },
    {
      key: "assessment_id",
      header: "Assessment",
      render: (item) => <code className="risk-id">{item.assessment_id}</code>,
    },
    {
      key: "agent_ref",
      header: "Agent reference",
      render: (item) => (
        <code className="risk-id">{item.context.agent_ref}</code>
      ),
    },
    {
      key: "request_id",
      header: "Request reference",
      render: (item) => (
        <code className="risk-id">{item.context.request_id}</code>
      ),
    },
    {
      key: "category",
      header: "Risk category",
      render: (item) => (
        <RiskCategoryBadge category={displayedCategory(item)} />
      ),
    },
    {
      key: "score",
      header: "Estimated risk",
      align: "right",
      render: (item) =>
        item.explanation.score === null ? (
          <span className="risk-score-unknown">Not assessed</span>
        ) : (
          `${percent(item.explanation.score)} / 100`
        ),
    },
    {
      key: "coverage",
      header: "Coverage",
      align: "right",
      render: (item) => percent(item.explanation.coverage),
    },
    {
      key: "actions",
      header: "Details",
      render: (item) => (
        <Button variant="ghost" size="sm" onClick={() => setSelected(item)}>
          View assessment
        </Button>
      ),
    },
  ];
  const agentColumns: readonly DataColumn<RiskAgentSummary>[] = [
    {
      key: "agentRef",
      header: "Agent reference",
      render: (item) => <code className="risk-id">{item.agentRef}</code>,
    },
    {
      key: "count",
      header: "Assessments in result",
      align: "right",
      render: (item) => item.count,
    },
    {
      key: "category",
      header: "Latest category",
      render: (item) => (
        <RiskCategoryBadge category={displayedCategory(item.latest)} />
      ),
    },
    {
      key: "score",
      header: "Latest estimated risk",
      align: "right",
      render: (item) =>
        item.latest.explanation.score === null ? (
          <span className="risk-score-unknown">Not assessed</span>
        ) : (
          percent(item.latest.explanation.score)
        ),
    },
    {
      key: "assessed_at",
      header: "Latest assessment",
      render: (item) => (
        <time dateTime={item.latest.assessed_at}>
          {utc(item.latest.assessed_at)}
        </time>
      ),
    },
    {
      key: "detail",
      header: "Details",
      render: (item) => (
        <Button
          variant="ghost"
          size="sm"
          onClick={() => setSelected(item.latest)}
        >
          View latest
        </Button>
      ),
    },
  ];

  function exportReport() {
    if (!page || !serverSession || pageSource !== "live") return;
    const exportObject = {
      report_type: "SentinelAI X risk assessment review",
      report_version: "1.0",
      generated_at: new Date().toISOString(),
      source: "GET /api/v1/risk/assessments",
      provenance: pageSource,
      organization_scope:
        state.status === "authenticated"
          ? (state.session?.activeOrganizationId ?? null)
          : null,
      completeness: lowerBound
        ? "partial_current_page"
        : "complete_within_returned_page",
      page: { offset: page.offset, limit: page.limit, has_more: page.has_more },
      filters: {
        from_utc: from || null,
        to_utc: to || null,
        category,
        search_applied: Boolean(search),
      },
      metric_definitions: {
        score:
          "Risk aggregation estimate in [0,1]; it is not a calibrated probability unless a separately validated calibration artifact says otherwise.",
        category:
          "Assessment category returned by the stored assessment and its captured configuration.",
        coverage:
          "Sum of effective evidence weights divided by total configured weights; it is not model confidence.",
        contribution:
          "Risk-weighted factor attribution returned by the aggregation service; contributions should sum to score within serialization precision.",
        authorization:
          "Independent authorization outcome is not part of this assessment report.",
      },
      limitations: [
        "Experimental configuration defaults are not scientifically validated.",
        "The report contains only records returned on the current API page after local filters.",
        "Risk is evidence for independent policy evaluation; it never grants or denies access.",
      ],
      assessments: filteredRows.map(
        ({ assessment_id, assessed_at, config, explanation }) => ({
          assessment_id,
          assessed_at,
          config_version: config.version ?? null,
          explanation,
        }),
      ),
    };
    const blob = new Blob([JSON.stringify(exportObject, null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `sentinelai-risk-review-${new Date().toISOString().slice(0, 10)}.json`;
    anchor.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="risk-analysis" id="risk-analysis-main">
      <header className="risk-header">
        <div>
          <p className="risk-eyebrow">
            <Scale size={14} aria-hidden="true" /> CENTRAL RISK / EVIDENCE
            AGGREGATION
          </p>
          <h1>Risk analysis</h1>
          <p>
            Review evidence-weighted risk estimates, factor status and data
            coverage. Risk is advisory evidence for a separate authorization
            process, not an access decision or a calibrated probability.
          </p>
        </div>
        <StatusIndicator
          label="Advisory · authorization independent"
          tone="info"
          icon={<ShieldAlert size={13} />}
        />
      </header>
      {state.session?.source === "development-mock" && (
        <div className="risk-source-banner" role="status">
          DEVELOPMENT MOCK IDENTITY · protected risk assessments are not
          queried. Any returned mock page is labeled below and is not
          operational evidence.
        </div>
      )}
      {!serverSession && state.session?.source !== "development-mock" && (
        <div className="risk-source-banner" role="status">
          A server-verified session is required for organization-scoped risk
          assessment history.
        </div>
      )}
      {query.data && (
        <div className="risk-provenance" role="status">
          {pageSource === "development-mock"
            ? "Development API mock · not security findings."
            : "Gateway risk assessment response · report provenance reflects the API adapter; the contract does not attest the upstream evidence source."}
        </div>
      )}

      <section
        className="risk-filter-panel"
        aria-label="Risk assessment filters"
      >
        <SearchField
          label="Search current risk page"
          placeholder="Assessment, agent, request or decision UUID"
          value={search}
          onChange={(value) => setSearch(value)}
        />
        <DateRangeSelector
          label="Assessment date (UTC)"
          from={from}
          to={to}
          onChange={(range) => {
            setFrom(range.from);
            setTo(range.to);
            setOffset(0);
          }}
          error={
            !boundsValid
              ? "Start date must be on or before the end date."
              : undefined
          }
        />
        <label className="risk-filter-field">
          <span>Risk category</span>
          <select
            value={category}
            onChange={(event) => setCategory(event.target.value)}
          >
            <option value="all">All categories</option>
            {CATEGORIES.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </select>
        </label>
        <Button
          variant="secondary"
          leadingIcon={<RefreshCw size={14} />}
          disabled={!serverSession || query.isFetching}
          onClick={() => void query.refetch()}
        >
          Refresh
        </Button>
        <Button
          variant="secondary"
          leadingIcon={<Download size={14} />}
          disabled={
            !serverSession ||
            pageSource !== "live" ||
            !page ||
            !filteredRows.length
          }
          onClick={exportReport}
        >
          Export research JSON
        </Button>
        <p className="risk-filter-note">
          Start date is sent as API `since`; end date, category and search are
          applied to the loaded page.{" "}
          {lowerBound
            ? "The collection has more pages; metrics and export are partial until you page through the result."
            : ""}
        </p>
        {!boundsValid && (
          <p className="risk-filter-error" role="alert">
            Choose a valid date range before interpreting filtered values.
          </p>
        )}
      </section>

      <div className="risk-freshness-row">
        <DashboardFreshness
          updatedAt={query.dataUpdatedAt}
          refreshing={query.isFetching}
          stale={Boolean(query.data && query.isStale)}
          source={pageSource}
        />
        <span className="risk-result-window">
          {page
            ? `Page ${Math.floor(page.offset / page.limit) + 1} · ${dateRecords.length}${lowerBound ? "+" : ""} matching assessments in loaded page`
            : query.isLoading
              ? "Loading result window"
              : "Assessment window unavailable"}
        </span>
      </div>

      <section className="risk-overview" aria-label="Risk assessment overview">
        <MetricCard
          label="Assessments in window"
          value={boundsValid ? countLabel : "Unavailable"}
          detail={
            page
              ? lowerBound
                ? "Loaded page count; additional pages exist."
                : "Count within returned server result window."
              : "No successful assessment page is available."
          }
          icon={<Scale size={16} />}
        />
        <MetricCard
          label="Known numeric estimates"
          value={
            boundsValid && page
              ? `${knownScores.length}${lowerBound ? "+" : ""}`
              : "Unavailable"
          }
          detail="Scores actually returned; UNKNOWN results are excluded."
          icon={<ShieldAlert size={16} />}
        />
        <MetricCard
          label="UNKNOWN / null score"
          value={
            boundsValid && page
              ? `${unknownCount}${lowerBound ? "+" : ""}`
              : "Unavailable"
          }
          detail="Insufficient usable evidence or explicit UNKNOWN category."
          icon={<Info size={16} />}
        />
        <MetricCard
          label="Mean evidence coverage"
          value={
            boundsValid && meanCoverage !== null
              ? percent(meanCoverage)
              : boundsValid && page
                ? "No assessments"
                : "Unavailable"
          }
          detail="Average returned coverage; not confidence or accuracy."
          icon={<Scale size={16} />}
        />
        <MetricCard
          label="Incomplete or stale signals"
          value={
            boundsValid && page
              ? `${incompleteCount}${lowerBound ? "+" : ""}`
              : "Unavailable"
          }
          detail="Assessments with at least one factor not marked used."
          icon={<Info size={16} />}
        />
      </section>

      <div className="risk-separation-banner" role="note">
        <Info size={15} aria-hidden="true" />
        <p>
          <strong>Risk and authorization are distinct.</strong> This collection
          has no decision outcome field. The policy engine evaluates
          independently; a low estimate does not authorize a request and a high
          estimate does not itself deny it.{" "}
          <Link href="/zero-trust">
            Review authorization records{" "}
            <ArrowUpRight size={12} aria-hidden="true" />
          </Link>
        </p>
      </div>

      {query.isLoading && !page ? (
        <LoadingSkeleton lines={5} />
      ) : query.isError && !page ? (
        <ErrorState
          title="Risk assessment service unavailable"
          description="The organization-scoped risk assessment collection could not be loaded."
          retry={() => void query.refetch()}
        />
      ) : !serverSession && !page ? (
        <DataUnavailable detail="Protected risk records are not queried without a verified server session and organization." />
      ) : !page ? (
        <DataUnavailable detail="No successful response from GET /api/v1/risk/assessments is available." />
      ) : !boundsValid ? (
        <EmptyState
          title="Date range is invalid"
          description="Correct the assessment date range to show metrics, charts and tables."
        />
      ) : (
        <>
          <div className="risk-chart-grid">
            <Card
              title="Risk classification distribution"
              description={`Counts by returned assessment category · ${lowerBound ? "loaded page only" : "returned window"}`}
            >
              <DistributionChart
                items={distribution}
                scopeNote="Categories are backend assessment labels, not authorization decisions. An empty response is not a LOW assessment."
                emptyLabel="No assessments in the selected result window"
              />
            </Card>
            <Card
              title="Historical risk assessment trend"
              description="Assessment counts by reported assessed_at date · current result window"
            >
              <TrendChart
                title="Risk assessments by day"
                points={trend}
                emptyLabel="No assessments in this date range"
                scopeNote={`${lowerBound ? "Current API page only; trend may omit later pages." : "Complete within the current API result window."} This plots assessment volume, not average risk or severity.`}
                recordCount={dateRecords.length}
              />
            </Card>
          </div>

          {focusAssessment && (
            <div className="risk-chart-grid">
              <Card
                title="Factor contribution profile"
                description={`Returned contributions for assessment ${focusAssessment.assessment_id}`}
              >
                <FactorContributionChart assessment={focusAssessment} />
              </Card>
              <Card
                title="Coverage and confidence"
                description="Keep evidence coverage distinct from model confidence"
              >
                <div className="risk-coverage-panel">
                  <div>
                    <span>Evidence coverage</span>
                    <strong>
                      {percent(focusAssessment.explanation.coverage)}
                    </strong>
                    <div
                      className="risk-coverage-track"
                      role="img"
                      aria-label={`Evidence coverage ${percent(focusAssessment.explanation.coverage)}; not confidence`}
                    >
                      <span
                        style={{
                          width: `${focusAssessment.explanation.coverage * 100}%`,
                        }}
                      />
                    </div>
                    <small>
                      Effective signal weight divided by total configured
                      weight.
                    </small>
                  </div>
                  <ModelConfidenceIndicator confidence={null} />
                  <DataUnavailable
                    title="Confidence interval not returned"
                    detail="Assessment schema does not include an aggregate confidence interval or calibrated probability."
                  />
                </div>
              </Card>
            </div>
          )}

          <Card
            title="Agent-level risk assessment summary"
            description={`Grouped by verified agent_ref from the current filtered page · ${lowerBound ? "partial counts" : "returned page"}`}
          >
            <DataTable
              caption="Agent references and their latest assessment in the loaded risk page"
              columns={agentColumns}
              rows={agentSummaries}
              getRowId={(row) => row.agentRef}
              empty={
                <EmptyState
                  title="No agent assessments match"
                  description="No assessments were returned for these filters; this does not mean the agents are low risk."
                />
              }
            />
          </Card>

          <Card
            title="Request-level risk history"
            description={`${visibleRecords.length} matching assessments · UNKNOWN and null scores remain explicit`}
          >
            <DataTable
              caption="Request-level risk assessment history returned by the Gateway"
              columns={riskColumns}
              rows={visibleRecords}
              getRowId={(item) => item.assessment_id}
              empty={
                <EmptyState
                  title="No assessments match this view"
                  description="The API page contains no records matching the selected filters. Unavailable or absent results are not treated as LOW risk."
                />
              }
            />
            <Pagination
              offset={page.offset}
              limit={page.limit}
              hasMore={page.has_more}
              onOffsetChange={(next) => {
                setOffset(next);
                setSelected(undefined);
              }}
              label="Risk assessments"
            />
          </Card>

          <div className="risk-detail-grid">
            {selected ? (
              <RiskDetailDrawer
                assessment={selected}
                open
                onOpenChange={(open) => {
                  if (!open) setSelected(undefined);
                }}
              />
            ) : null}
            <Card
              title="Compare assessments"
              description="Comparison uses only values returned for two records on this page"
            >
              <div className="risk-compare-controls">
                <label>
                  <span>First assessment</span>
                  <select
                    value={comparisonLeft?.assessment_id ?? ""}
                    onChange={(event) => setCompareLeft(event.target.value)}
                    aria-label="Select first risk assessment to compare"
                  >
                    {visibleRecords.map((item) => (
                      <option
                        key={item.assessment_id}
                        value={item.assessment_id}
                      >
                        {item.assessment_id.slice(0, 8)}… ·{" "}
                        {item.explanation.category} · {utc(item.assessed_at)}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  <span>Second assessment</span>
                  <select
                    value={comparisonRight?.assessment_id ?? ""}
                    onChange={(event) => setCompareRight(event.target.value)}
                    aria-label="Select second risk assessment to compare"
                  >
                    {visibleRecords.map((item) => (
                      <option
                        key={item.assessment_id}
                        value={item.assessment_id}
                      >
                        {item.assessment_id.slice(0, 8)}… ·{" "}
                        {item.explanation.category} · {utc(item.assessed_at)}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              {comparisonLeft && comparisonRight ? (
                <div className="risk-comparison-values">
                  <div>
                    <span>First</span>
                    <RiskCategoryBadge
                      category={displayedCategory(comparisonLeft)}
                    />
                    <strong>
                      {comparisonLeft.explanation.score === null
                        ? "Not assessed"
                        : percent(comparisonLeft.explanation.score)}
                    </strong>
                    <small>Config v{comparisonLeft.config.version}</small>
                  </div>
                  <div>
                    <span>Second</span>
                    <RiskCategoryBadge
                      category={displayedCategory(comparisonRight)}
                    />
                    <strong>
                      {comparisonRight.explanation.score === null
                        ? "Not assessed"
                        : percent(comparisonRight.explanation.score)}
                    </strong>
                    <small>Config v{comparisonRight.config.version}</small>
                  </div>
                  <div>
                    <span>Score delta</span>
                    <strong>
                      {comparisonDelta === null
                        ? "Unavailable"
                        : `${comparisonDelta > 0 ? "+" : ""}${percent(comparisonDelta)}`}
                    </strong>
                    <small>
                      Second minus first; score comparison may span different
                      configurations.
                    </small>
                  </div>
                </div>
              ) : (
                <EmptyState
                  title="Two assessments required"
                  description="Load at least two assessment records in the current filtered page to compare returned values."
                />
              )}
            </Card>
            <Card
              title="Configuration and signal coverage"
              description={
                focusAssessment
                  ? `Captured configuration v${focusAssessment.config.version}`
                  : "Configuration is unavailable without an assessment"
              }
            >
              {focusAssessment ? (
                <>
                  <dl className="risk-config-list">
                    <div>
                      <dt>Version</dt>
                      <dd>{focusAssessment.config.version ?? "Unavailable"}</dd>
                    </div>
                    <div>
                      <dt>Weights</dt>
                      <dd>
                        {focusAssessment.config.weights
                          ? Object.entries(focusAssessment.config.weights)
                              .map(([key, value]) => `${key}: ${value}`)
                              .join(" · ")
                          : "Not returned"}
                      </dd>
                    </div>
                    <div>
                      <dt>Coverage floor</dt>
                      <dd>{percent(focusAssessment.config.min_coverage)}</dd>
                    </div>
                    <div>
                      <dt>Thresholds (MEDIUM / HIGH / CRITICAL)</dt>
                      <dd>
                        {[
                          focusAssessment.config.medium,
                          focusAssessment.config.high,
                          focusAssessment.config.critical,
                        ]
                          .map((value) => percent(value))
                          .join(" / ")}
                      </dd>
                    </div>
                    <div>
                      <dt>Max signal age</dt>
                      <dd>
                        {focusAssessment.config.max_age_seconds === undefined
                          ? "Not returned"
                          : `${focusAssessment.config.max_age_seconds} seconds`}
                      </dd>
                    </div>
                  </dl>
                  <p className="risk-limit-note">
                    Thresholds and weights are taken from this assessment’s
                    stored configuration. Project documentation identifies the
                    initial configuration as experimental and not scientifically
                    validated. No configuration edit controls are available
                    here.
                  </p>
                </>
              ) : (
                <DataUnavailable detail="No assessment was returned; risk configuration values are unavailable." />
              )}
            </Card>
          </div>
        </>
      )}

      <section
        className="risk-metric-definitions"
        aria-label="Risk metric definitions and limitations"
      >
        <h2>Metric definitions and limitations</h2>
        <div>
          <article>
            <h3>Risk score</h3>
            <p>
              Weighted estimate derived from usable service signals. It is not a
              calibrated probability and is not proof of malicious intent.
            </p>
          </article>
          <article>
            <h3>Evidence coverage</h3>
            <p>
              Effective weights for fresh, available, nonzero-confidence signals
              divided by total configured weight. Coverage is not confidence.
            </p>
          </article>
          <article>
            <h3>Factor contribution</h3>
            <p>
              Backend-returned weighted factor term; contribution values should
              sum to the score within serialization precision. They are not
              causal attributions.
            </p>
          </article>
          <article>
            <h3>Authorization</h3>
            <p>
              Independent policy decision with separate authority. The risk
              report contains decision references but no allow/deny outcome.
            </p>
          </article>
          <article>
            <h3>Thresholds</h3>
            <p>
              Values are read from each saved assessment configuration.
              Documented initial defaults are experimental, not scientifically
              validated.
            </p>
          </article>
          <article>
            <h3>Completeness</h3>
            <p>
              Counts, trends, summaries and exports are restricted to the
              current paginated API result and active filters.
            </p>
          </article>
        </div>
      </section>
      <footer className="risk-footer">
        <span>
          Source: GET /api/v1/risk/assessments · organization scope is set by
          the verified server session.
        </span>
        <span>
          {freshAssessment
            ? `Latest returned assessment: ${utc(freshAssessment.assessed_at)}`
            : `Assessment data state: ${freshness.state}`}
        </span>
      </footer>
    </div>
  );
}
