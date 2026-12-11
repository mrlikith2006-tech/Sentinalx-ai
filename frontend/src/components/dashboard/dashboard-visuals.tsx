import type { ReactNode } from "react";
import { AlertCircle, Info, RefreshCw } from "lucide-react";
import {
  DataTable,
  EmptyState,
  ErrorState,
  LoadingSkeleton,
  StatusIndicator,
  type StatusTone,
} from "@/components/ui";
import type {
  ChartPoint,
  DistributionItem,
} from "@/components/dashboard/metrics";

export function DashboardMetric({
  title,
  value,
  detail,
  loading = false,
  error = false,
  tone = "neutral",
  source,
}: {
  title: string;
  value?: string;
  detail: string;
  loading?: boolean;
  error?: boolean;
  tone?: StatusTone;
  source?: string;
}) {
  const displayed =
    loading && value === undefined
      ? "Loading"
      : error && value === undefined
        ? "Unavailable"
        : (value ?? "Unavailable");
  return (
    <article
      className={`dash-metric dash-metric-${tone}`}
      aria-label={`${title}: ${displayed}`}
    >
      <div className="dash-metric-title">
        {title}
        <span aria-hidden="true" className="dash-metric-mark" />
      </div>
      <strong
        className={loading && value === undefined ? "dash-metric-pending" : ""}
      >
        {displayed}
      </strong>
      <p>{detail}</p>
      {source && <span className="dash-metric-source">{source}</span>}
    </article>
  );
}

export function DashboardSection({
  title,
  subtitle,
  children,
  className = "",
  action,
}: {
  title: string;
  subtitle?: string;
  children: ReactNode;
  className?: string;
  action?: ReactNode;
}) {
  return (
    <section className={`dash-panel ${className}`} aria-label={title}>
      <header className="dash-panel-head">
        <div>
          <h2>{title}</h2>
          {subtitle && <p>{subtitle}</p>}
        </div>
        {action}
      </header>
      {children}
    </section>
  );
}

export function DataUnavailable({
  title = "Unavailable from current contract",
  detail,
}: {
  title?: string;
  detail: string;
}) {
  return (
    <div className="dash-unavailable" role="status">
      <Info size={17} aria-hidden="true" />
      <div>
        <strong>{title}</strong>
        <p>{detail}</p>
      </div>
    </div>
  );
}

export function ChartState({
  loading,
  error,
  emptyLabel,
  hasRecords,
  unavailableDetail,
  retry,
}: {
  loading: boolean;
  error: boolean;
  emptyLabel: string;
  hasRecords: boolean;
  unavailableDetail?: string;
  retry?: () => void;
}) {
  if (loading)
    return (
      <div className="dash-chart-state">
        <LoadingSkeleton lines={3} />
      </div>
    );
  if (error)
    return (
      <div className="dash-chart-state">
        <ErrorState
          title="Data could not be loaded"
          description="This panel is unavailable. Other dashboard sections may still be current."
          retry={retry}
        />
      </div>
    );
  if (unavailableDetail) return <DataUnavailable detail={unavailableDetail} />;
  if (!hasRecords)
    return (
      <div className="dash-chart-state">
        <EmptyState
          title={emptyLabel}
          description="The API returned no matching records for the current filters."
        />
      </div>
    );
  return null;
}

export function TrendChart({
  title,
  points,
  emptyLabel,
  scopeNote,
  loading = false,
  error = false,
  recordCount,
  unavailableDetail,
}: {
  title: string;
  points: readonly ChartPoint[];
  emptyLabel: string;
  scopeNote: string;
  loading?: boolean;
  error?: boolean;
  recordCount: number;
  unavailableDetail?: string;
}) {
  if (loading || error || unavailableDetail || recordCount <= 0) {
    return (
      <div className="dash-chart-content">
        <ChartState
          loading={loading}
          error={error}
          emptyLabel={emptyLabel}
          hasRecords={recordCount > 0}
          unavailableDetail={unavailableDetail}
        />
      </div>
    );
  }
  if (!points.length)
    return (
      <div className="dash-chart-content">
        <DataUnavailable detail="Records were returned, but their timestamps are absent or outside the selected date bounds." />
      </div>
    );
  const width = 680;
  const height = 190;
  const padding = { top: 18, right: 18, bottom: 33, left: 30 };
  const max = Math.max(1, ...points.map((point) => point.value));
  const chartWidth = width - padding.left - padding.right;
  const chartHeight = height - padding.top - padding.bottom;
  const coordinates = points.map((point, index) => ({
    x:
      padding.left +
      (points.length === 1
        ? chartWidth / 2
        : (index / (points.length - 1)) * chartWidth),
    y: padding.top + chartHeight - (point.value / max) * chartHeight,
  }));
  const path = coordinates.map((point) => `${point.x},${point.y}`).join(" ");
  const summary = points
    .map((point) => `${point.label}: ${point.value}`)
    .join("; ");
  return (
    <div className="dash-chart-content">
      <figure className="dash-trend-figure">
        <svg
          viewBox={`0 0 ${width} ${height}`}
          role="img"
          aria-label={`${title}. ${summary}`}
          preserveAspectRatio="none"
        >
          <line
            x1={padding.left}
            y1={height - padding.bottom}
            x2={width - padding.right}
            y2={height - padding.bottom}
            className="dash-axis"
          />
          <line
            x1={padding.left}
            y1={padding.top}
            x2={padding.left}
            y2={height - padding.bottom}
            className="dash-axis"
          />
          <line
            x1={padding.left}
            y1={padding.top + chartHeight / 2}
            x2={width - padding.right}
            y2={padding.top + chartHeight / 2}
            className="dash-grid-line"
          />
          <polyline points={path} fill="none" className="dash-trend-line" />
          {coordinates.map((point, index) => (
            <circle
              key={`${points[index].label}-${index}`}
              cx={point.x}
              cy={point.y}
              r="3.5"
              className="dash-trend-point"
            >
              <title>
                {points[index].label}: {points[index].value}
              </title>
            </circle>
          ))}
          <text
            x={padding.left - 8}
            y={padding.top + 4}
            textAnchor="end"
            className="dash-svg-label"
          >
            {max}
          </text>
          <text
            x={padding.left - 8}
            y={height - padding.bottom}
            textAnchor="end"
            className="dash-svg-label"
          >
            0
          </text>
          <text x={padding.left} y={height - 8} className="dash-svg-label">
            {points[0].label}
          </text>
          <text
            x={width - padding.right}
            y={height - 8}
            textAnchor="end"
            className="dash-svg-label"
          >
            {points[points.length - 1].label}
          </text>
        </svg>
      </figure>
      <details className="dash-chart-table">
        <summary>View daily counts</summary>
        <DataTable
          caption={title}
          columns={[
            { key: "label", header: "Date (UTC)" },
            { key: "value", header: "Count", align: "right" },
          ]}
          rows={points}
          getRowId={(point) => point.label}
        />
      </details>
      <p className="dash-chart-note">{scopeNote}</p>
    </div>
  );
}

export function DistributionChart({
  items,
  scopeNote,
  emptyLabel = "No matching records",
  loading = false,
  error = false,
  unavailableDetail,
}: {
  items: readonly DistributionItem[];
  scopeNote: string;
  emptyLabel?: string;
  loading?: boolean;
  error?: boolean;
  unavailableDetail?: string;
}) {
  const hasRecords = items.some((item) => item.value > 0);
  if (loading || error || unavailableDetail || !hasRecords) {
    return (
      <div className="dash-chart-content">
        <ChartState
          loading={loading}
          error={error}
          emptyLabel={emptyLabel}
          hasRecords={hasRecords}
          unavailableDetail={unavailableDetail}
        />
      </div>
    );
  }
  const max = Math.max(1, ...items.map((item) => item.value));
  const toneMap: Record<DistributionItem["tone"], string> = {
    success: "success",
    warning: "warning",
    critical: "critical",
    info: "info",
    unknown: "unknown",
    neutral: "neutral",
  };
  return (
    <div className="dash-chart-content">
      <ul className="dash-distribution" aria-label="Distribution">
        {items.map((item) => (
          <li key={item.label}>
            <span>{item.label}</span>
            <div className="dash-distribution-track" aria-hidden="true">
              <span
                className={`dash-bar dash-bar-${toneMap[item.tone]}`}
                style={{
                  width: `${item.value ? Math.max(2, (item.value / max) * 100) : 0}%`,
                }}
              />
            </div>
            <strong>{item.value}</strong>
          </li>
        ))}
      </ul>
      <p className="dash-chart-note">{scopeNote}</p>
    </div>
  );
}

export function DashboardFreshness({
  updatedAt,
  refreshing,
  stale,
  source,
}: {
  updatedAt: number;
  refreshing: boolean;
  stale: boolean;
  source: string;
}) {
  const date = updatedAt
    ? new Date(updatedAt).toLocaleTimeString([], {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      })
    : "No successful fetch";
  const tone: StatusTone = stale
    ? "warning"
    : source === "development-mock"
      ? "synthetic"
      : updatedAt
        ? "success"
        : "unknown";
  const label =
    refreshing && stale
      ? "Refreshing · cached data may be stale"
      : refreshing
        ? "Refreshing"
        : stale
          ? "Cached · may be stale"
          : source === "development-mock"
            ? "Development mock"
            : updatedAt
              ? "Current API response"
              : "Unavailable";
  return (
    <div className="dash-freshness">
      <span className="dash-freshness-icon" aria-hidden="true">
        <RefreshCw size={14} className={refreshing ? "dash-refreshing" : ""} />
      </span>
      <div>
        <span>Data freshness</span>
        <div>
          <StatusIndicator label={label} tone={tone} />{" "}
          <time
            dateTime={updatedAt ? new Date(updatedAt).toISOString() : undefined}
          >
            {date}
          </time>
        </div>
        <small>
          {source === "development-mock"
            ? "Synthetic preview data"
            : source === "live"
              ? "Gateway response; underlying record provenance is not specified by the contract."
              : "No source data"}
        </small>
      </div>
    </div>
  );
}

export function SectionError({ message }: { message: string }) {
  return (
    <div className="dash-inline-error" role="status">
      <AlertCircle size={14} aria-hidden="true" />
      {message}
    </div>
  );
}
