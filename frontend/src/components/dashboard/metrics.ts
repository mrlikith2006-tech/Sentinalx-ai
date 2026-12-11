import type { z } from "zod";
import type {
  AgentSchema,
  EventSchema,
  ExperimentSchema,
  RiskAssessmentSchema,
  AssessmentRecordSchema,
} from "@/lib/api/schemas";
import type { ApiPage } from "@/types/api";

export type DashboardEvent = z.infer<typeof EventSchema>;
export type RiskAssessment = z.infer<typeof RiskAssessmentSchema>;
export type SecurityAssessmentRecord = z.infer<typeof AssessmentRecordSchema>;
export type AgentRecord = z.infer<typeof AgentSchema>;
export type ExperimentRecord = z.infer<typeof ExperimentSchema>;

export interface ChartPoint {
  label: string;
  value: number;
}
export interface DistributionItem {
  label: string;
  value: number;
  tone: "success" | "warning" | "critical" | "info" | "unknown" | "neutral";
}
export interface RangeBounds {
  startDate: string;
  endDate: string;
}

export function startDateToSince(startDate: string): string | undefined {
  if (!startDate) return undefined;
  const parsed = new Date(`${startDate}T00:00:00.000Z`);
  return Number.isNaN(parsed.getTime()) ? undefined : parsed.toISOString();
}

export function isValidDateRange({ startDate, endDate }: RangeBounds): boolean {
  return !startDate || !endDate || startDate <= endDate;
}

function utcDate(timestamp: string): string | undefined {
  const value = new Date(timestamp);
  return Number.isFinite(value.getTime())
    ? value.toISOString().slice(0, 10)
    : undefined;
}

export function isWithinDateRange(
  timestamp: string | undefined,
  { startDate, endDate }: RangeBounds,
): boolean {
  if (!isValidDateRange({ startDate, endDate })) return false;
  if (!timestamp) return !startDate && !endDate;
  const date = utcDate(timestamp);
  if (!date) return false;
  return (!startDate || date >= startDate) && (!endDate || date <= endDate);
}

export function pageCount<T>(
  page: ApiPage<T> | undefined,
  matchingCount?: number,
): { value: string; detail: string } | null {
  if (!page) return null;
  const count = matchingCount ?? page.items.length;
  if (!page.has_more)
    return {
      value: String(count),
      detail: "Complete within the selected server result window.",
    };
  if (matchingCount === undefined)
    return {
      value: `${page.items.length}+`,
      detail: `At least ${page.items.length}; additional records remain beyond this page.`,
    };
  return {
    value: count ? `≥${count}` : "Partial",
    detail: `At least ${count} matching records in the loaded page; more records may exist.`,
  };
}

export function countByDay<T>(
  items: readonly T[],
  timestampOf: (item: T) => string | undefined,
  bounds: RangeBounds,
): ChartPoint[] {
  const counts = new Map<string, number>();
  for (const item of items) {
    const timestamp = timestampOf(item);
    if (!timestamp || !isWithinDateRange(timestamp, bounds)) continue;
    const day = utcDate(timestamp);
    if (!day) continue;
    counts.set(day, (counts.get(day) ?? 0) + 1);
  }
  return [...counts.entries()]
    .sort(([left], [right]) => left.localeCompare(right))
    .map(([label, value]) => ({ label, value }));
}

export function sumByCategory<T, K extends string>(
  items: readonly T[],
  categoryOf: (item: T) => K | undefined,
  categories: readonly {
    key: K;
    label: string;
    tone: DistributionItem["tone"];
  }[],
): DistributionItem[] {
  const counts = new Map<K, number>();
  for (const item of items) {
    const category = categoryOf(item);
    if (category !== undefined)
      counts.set(category, (counts.get(category) ?? 0) + 1);
  }
  return categories.map(({ key, label, tone }) => ({
    label,
    value: counts.get(key) ?? 0,
    tone,
  }));
}

export function assessmentsByRiskCategory(items: readonly RiskAssessment[]) {
  return sumByCategory(items, (item) => item.explanation.category, [
    { key: "CRITICAL", label: "Critical", tone: "critical" },
    { key: "HIGH", label: "High", tone: "critical" },
    { key: "MEDIUM", label: "Medium", tone: "warning" },
    { key: "LOW", label: "Low", tone: "success" },
    { key: "UNKNOWN", label: "Unknown", tone: "unknown" },
  ]);
}

export function countedKinds(
  items: readonly DashboardEvent[],
  kinds: readonly DashboardEvent["kind"][],
) {
  return items.filter((item) => kinds.includes(item.kind)).length;
}

export function latestEventsByProducer(items: readonly DashboardEvent[]) {
  const latest = new Map<string, DashboardEvent>();
  for (const item of items) {
    if (
      !item.occurred_at ||
      !item.producer ||
      !item.kind.startsWith("service.")
    )
      continue;
    const previous = latest.get(item.producer);
    if (
      !previous?.occurred_at ||
      Date.parse(item.occurred_at) > Date.parse(previous.occurred_at)
    )
      latest.set(item.producer, item);
  }
  return [...latest.entries()].sort(([left], [right]) =>
    left.localeCompare(right),
  );
}
