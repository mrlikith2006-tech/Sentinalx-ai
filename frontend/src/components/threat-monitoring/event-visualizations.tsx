"use client";

import { memo } from "react";
import {
  DistributionChart,
  TrendChart,
} from "@/components/dashboard/dashboard-visuals";
import { countByDay } from "@/components/dashboard/metrics";
import type { MonitoredEvent } from "@/components/threat-monitoring/event-model";

export const EventVisualizations = memo(function EventVisualizations({
  items,
  loading,
  unavailableDetail,
}: {
  items: readonly MonitoredEvent[];
  loading: boolean;
  unavailableDetail?: string;
}) {
  const trend = countByDay(items, (item) => item.event.occurred_at, {
    startDate: "",
    endDate: "",
  });
  const categories = [
    "security",
    "authorization",
    "approval",
    "privacy",
    "risk",
    "agent",
    "service",
    "research",
  ] as const;
  const counts = new Map<MonitoredEvent["category"], number>();
  for (const item of items)
    counts.set(item.category, (counts.get(item.category) ?? 0) + 1);
  const values = categories.map((category) => ({
    label: category,
    value: counts.get(category) ?? 0,
    tone:
      category === "authorization"
        ? ("critical" as const)
        : category === "risk"
          ? ("warning" as const)
          : category === "service"
            ? ("info" as const)
            : ("neutral" as const),
  }));
  const sourceNote =
    "Source: filtered REST page merged with bounded live event buffer. Live feed is best effort and does not replay missed events.";
  return (
    <div className="tm-chart-grid">
      <section className="tm-panel">
        <header>
          <h2>Event activity timeline</h2>
          <p>UTC day buckets from currently loaded event records.</p>
        </header>
        <TrendChart
          title="Security events by day"
          points={trend}
          emptyLabel="No events in selected window"
          scopeNote={sourceNote}
          recordCount={items.length}
          loading={loading}
          unavailableDetail={unavailableDetail}
        />
      </section>
      <section className="tm-panel">
        <header>
          <h2>Category distribution</h2>
          <p>Canonical v1 event kind prefixes.</p>
        </header>
        <DistributionChart
          items={values}
          emptyLabel="No events in selected window"
          scopeNote={sourceNote}
          loading={loading}
          unavailableDetail={unavailableDetail}
        />
      </section>
    </div>
  );
});
