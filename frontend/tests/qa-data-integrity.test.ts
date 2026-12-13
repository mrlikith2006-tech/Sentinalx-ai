/**
 * Phase 6 frontend QA — data integrity and presentation logic.
 *
 * Verifies that frontend logic represents source data faithfully:
 * unavailable data is never coerced to zero/healthy, mock data is labelled,
 * formula-injection is neutralized in exports, and advisory-only flags are
 * enforced by schema. All fixtures are synthetic.
 */
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  buildCollectionFilters,
  matchesMetadataText,
} from "../src/utils/filtering";
import {
  DEFAULT_PAGE_SIZE,
  MAX_PAGE_SIZE,
  nextOffset,
  normalizeCollectionParams,
  pageNumber,
  paginateLocal,
  previousOffset,
} from "../src/utils/pagination";
import { sortLocal, toApiSort } from "../src/utils/sorting";
import {
  dashboardDateDefaults,
  defaultDisplayPreferences,
  displayPreferencesSchema,
  persistDisplayPreferences,
  readDisplayPreferences,
} from "../src/lib/preferences/display-preferences";
import { useAppStore } from "../src/store/app-store";
import {
  allNavigationItems,
  appNavigation,
  isShellExempt,
  navigationItemForPath,
} from "../src/components/navigation/navigation-config";
import {
  assessmentsByRiskCategory,
  countByDay,
  countedKinds,
  isValidDateRange,
  isWithinDateRange,
  latestEventsByProducer,
  pageCount,
  startDateToSince,
  sumByCategory,
} from "../src/components/dashboard/metrics";
import type { DashboardEvent } from "../src/components/dashboard/metrics";
import {
  asMonitoredEvent,
  categoryForKind,
  eventKey,
  eventTimeBounds,
  fromLiveFrame,
  matchesEventSearch,
  severityForKind,
  toSafeCsv,
} from "../src/components/threat-monitoring/event-model";
import type { MonitoredEvent } from "../src/components/threat-monitoring/event-model";
import {
  availableCategories,
  categories,
  categoryOf,
  decisionKind,
  eventIndex,
  matchesAudit,
  sameId,
} from "../src/components/audit-center/audit-model";
import type { AuditRecord } from "../src/components/zero-trust/types";
import { templates } from "../src/components/reports/report-catalog";
import type { ReportSnapshot } from "../src/components/reports/report-catalog";
import { reportMetadata } from "../src/components/reports/report-export";
import { buildReportArchive } from "../src/components/reports/report-archive";
import { ExplanationViewSchema } from "../src/components/explainable-ai/explanation-contract";
import { measured } from "../src/components/visualization/benchmark-types";
import { maskedEmail, spreadsheetCell } from "../src/lib/privacy-presentation";
import {
  notificationForFrame,
  notificationScope,
} from "../src/lib/notification-events";

const ORG = "11111111-1111-4111-8111-111111111111";
const SUBJ = "22222222-2222-4222-8222-222222222222";
const CORR = "33333333-3333-4333-8333-333333333333";
const EVENT_ID = "44444444-4444-4444-8444-444444444444";

function event(overrides: Partial<DashboardEvent> = {}): DashboardEvent {
  return {
    correlation_id: CORR,
    organization_id: ORG,
    subject_ref: SUBJ,
    kind: "security.assessed",
    producer: "gateway",
    ...overrides,
  } as DashboardEvent;
}

function monitored(kind: DashboardEvent["kind"]): MonitoredEvent {
  return asMonitoredEvent(
    event({
      kind,
      event_id: EVENT_ID,
      occurred_at: "2026-01-10T12:00:00Z",
      producer: kind.startsWith("service.") ? "monitor" : "gateway",
    }),
  );
}

describe("collection filters and metadata search", () => {
  it("buildCollectionFilters emits only allowlisted params", () => {
    const params = buildCollectionFilters({
      limit: 10,
      offset: 20,
      sort: "-created_at",
      since: "2026-01-01T00:00:00Z",
      id: EVENT_ID,
    });
    assert.equal(params.get("limit"), "10");
    assert.equal(params.get("offset"), "20");
    assert.equal(params.get("sort"), "-created_at");
    assert.equal(params.get("since"), "2026-01-01T00:00:00Z");
    assert.equal(params.get("id"), EVENT_ID);
    assert.equal(params.get("prompt"), null);
    assert.equal(params.get("payload"), null);
  });

  it("matchesMetadataText is case-insensitive and skips non-strings", () => {
    const rows = [
      { ref: "Agent-7", note: undefined, count: 3 },
      { ref: "agent-9", note: "blocked", count: 1 },
    ];
    assert.equal(matchesMetadataText(rows[0], ["ref"], "agent"), true);
    assert.equal(matchesMetadataText(rows[1], ["ref"], "AGENT"), true);
    assert.equal(matchesMetadataText(rows[0], ["note"], "x"), false);
    assert.equal(matchesMetadataText(rows[0], ["ref"], "  "), true);
    assert.equal(matchesMetadataText(rows[1], ["count" as never], "3"), false);
  });
});

describe("pagination", () => {
  it("normalizeCollectionParams clamps to contract bounds", () => {
    assert.equal(normalizeCollectionParams({ limit: 0 }).limit, 1);
    assert.equal(
      normalizeCollectionParams({ limit: 10_000 }).limit,
      MAX_PAGE_SIZE,
    );
    assert.equal(normalizeCollectionParams({}).limit, DEFAULT_PAGE_SIZE);
    assert.equal(normalizeCollectionParams({ offset: -5 }).offset, 0);
    assert.equal(normalizeCollectionParams({ offset: 1e9 }).offset, 100_000);
    assert.equal(normalizeCollectionParams({}).sort, "-created_at");
  });

  it("offset navigation and page numbers are consistent", () => {
    const page = { offset: 50, limit: 25, has_more: true };
    assert.equal(nextOffset(page), 75);
    assert.equal(nextOffset({ ...page, has_more: false }), null);
    assert.equal(previousOffset(50, 25), 25);
    assert.equal(previousOffset(10, 25), 0);
    assert.equal(pageNumber(50, 25), 3);
    assert.equal(pageNumber(0, 25), 1);
  });

  it("paginateLocal slices without mutating and reports has_more", () => {
    const items = Array.from({ length: 60 }, (_, i) => i);
    const page = paginateLocal(items, { limit: 25, offset: 25 });
    assert.deepEqual(page.items.slice(0, 3), [25, 26, 27]);
    assert.equal(page.items.length, 25);
    assert.equal(page.has_more, true);
    const last = paginateLocal(items, { limit: 25, offset: 50 });
    assert.equal(last.has_more, false);
    assert.equal(items.length, 60);
  });
});

describe("sorting", () => {
  const rows = [
    { name: "bravo", score: 2 },
    { name: "alpha", score: null },
    { name: "charlie", score: 10 },
  ];

  it("sortLocal orders numerically and strings with nulls last", () => {
    assert.deepEqual(
      sortLocal(rows, (r) => r.score, "asc").map((r) => r.name),
      ["bravo", "charlie", "alpha"],
    );
    assert.deepEqual(
      sortLocal(rows, (r) => r.name, "desc").map((r) => r.name),
      ["charlie", "bravo", "alpha"],
    );
    const original = [...rows];
    sortLocal(rows, (r) => r.score);
    assert.deepEqual(rows, original);
  });

  it("toApiSort only emits contract sort keys", () => {
    assert.equal(toApiSort("asc"), "created_at");
    assert.equal(toApiSort("desc"), "-created_at");
  });
});

describe("display preferences", () => {
  it("schema is strict and rejects unknown keys and bad enums", () => {
    assert.equal(
      displayPreferencesSchema.safeParse({
        ...defaultDisplayPreferences,
        evil: 1,
      }).success,
      false,
    );
    assert.equal(
      displayPreferencesSchema.safeParse({
        ...defaultDisplayPreferences,
        theme: "neon",
      }).success,
      false,
    );
    assert.equal(
      displayPreferencesSchema.safeParse({
        ...defaultDisplayPreferences,
        refreshMs: 45_000,
      }).success,
      false,
    );
  });

  it("read falls back to defaults on corrupt storage", () => {
    window.localStorage.setItem("sentinelai-x.display-preferences.v1", "{bad");
    assert.deepEqual(readDisplayPreferences(), defaultDisplayPreferences);
    window.localStorage.setItem(
      "sentinelai-x.display-preferences.v1",
      JSON.stringify({
        ...defaultDisplayPreferences,
        theme: "dark",
        extra: true,
      }),
    );
    assert.equal(readDisplayPreferences().theme, "system");
    window.localStorage.clear();
  });

  it("persist round-trips and dashboardDateDefaults covers ranges", () => {
    const prefs = { ...defaultDisplayPreferences, theme: "dark" as const };
    assert.equal(persistDisplayPreferences(prefs), true);
    assert.equal(readDisplayPreferences().theme, "dark");
    const now = new Date("2026-02-10T12:00:00Z");
    assert.deepEqual(dashboardDateDefaults("all", now), {
      startDate: "",
      endDate: "",
    });
    const week = dashboardDateDefaults("7d", now);
    assert.equal(week.endDate, "2026-02-10");
    assert.equal(week.startDate, "2026-02-04");
    window.localStorage.clear();
  });
});

describe("app store", () => {
  function resetStore() {
    useAppStore.setState({
      notifications: [],
      dashboardFilters: {
        timeRange: "24h",
        categories: [],
        minimumSeverity: "info",
        search: "",
        startDate: "",
        endDate: "",
        riskSeverity: "all",
        refreshIntervalMs: 0,
      },
    });
  }

  const notice = (id: string, scope = "s1:org1") => ({
    id,
    title: "t",
    message: "m",
    tone: "info" as const,
    source: "ui" as const,
    scope,
    category: "security" as const,
    href: "/x",
  });

  it("notifications dedupe by scope+id and cap at 50", () => {
    resetStore();
    const store = useAppStore.getState();
    store.addNotifications([notice("a"), notice("a"), notice("b", "s2:org2")]);
    assert.equal(useAppStore.getState().notifications.length, 2);
    for (let i = 0; i < 60; i++) store.addNotification(notice(`n${i}`));
    assert.equal(useAppStore.getState().notifications.length, 50);
    resetStore();
  });

  it("mark/dismiss/clear notifications behave", () => {
    resetStore();
    const store = useAppStore.getState();
    store.addNotifications([notice("a"), notice("b")]);
    store.markNotifications(["a"], true);
    let rows = useAppStore.getState().notifications;
    assert.equal(rows.find((r) => r.id === "a")?.read, true);
    assert.equal(rows.find((r) => r.id === "b")?.read, false);
    store.dismissNotification("a");
    rows = useAppStore.getState().notifications;
    assert.equal(rows.length, 1);
    store.clearNotifications();
    assert.equal(useAppStore.getState().notifications.length, 0);
    resetStore();
  });

  it("saveDisplayPreferences rejects invalid input and reports persistence", () => {
    resetStore();
    const store = useAppStore.getState();
    assert.equal(
      store.saveDisplayPreferences({
        ...defaultDisplayPreferences,
        theme: "neon" as never,
      }),
      "invalid",
    );
    const result = store.saveDisplayPreferences({
      ...defaultDisplayPreferences,
      theme: "dark",
    });
    assert.ok(["saved", "memory"].includes(result));
    assert.equal(useAppStore.getState().displayPreferences.theme, "dark");
    store.updateDashboardFilters({ search: "x", riskSeverity: "HIGH" });
    assert.equal(useAppStore.getState().dashboardFilters.search, "x");
    store.resetDashboardFilters();
    assert.equal(useAppStore.getState().dashboardFilters.search, "");
  });
});

describe("navigation configuration", () => {
  it("every nav item has title, href, icon and availability flag", () => {
    for (const group of appNavigation) {
      for (const item of group.items) {
        assert.ok(item.title && item.href.startsWith("/"));
        assert.equal(typeof item.available, "boolean");
        assert.ok(item.icon);
      }
    }
    assert.ok(allNavigationItems.length >= 15);
  });

  it("navigationItemForPath matches exact and nested paths", () => {
    assert.equal(navigationItemForPath("/dashboard")?.title, "Dashboard");
    assert.equal(
      navigationItemForPath("/agent-management/abc")?.title,
      "Agent Management",
    );
    assert.equal(navigationItemForPath("/nope"), undefined);
  });

  it("shell-exempt paths are the public/identity views", () => {
    for (const p of [
      "/",
      "/login",
      "/access-denied",
      "/components",
      "/workspace",
    ]) {
      assert.equal(isShellExempt(p), true, p);
    }
    assert.equal(isShellExempt("/dashboard"), false);
  });
});

describe("dashboard metrics — unavailable is not zero", () => {
  it("pageCount distinguishes complete, partial and absent pages", () => {
    assert.equal(pageCount(undefined), null);
    const full = pageCount({
      items: [1, 2],
      offset: 0,
      limit: 25,
      has_more: false,
    });
    assert.equal(full?.value, "2");
    const partial = pageCount({
      items: [1, 2],
      offset: 0,
      limit: 25,
      has_more: true,
    });
    assert.equal(partial?.value, "2+");
    const filtered = pageCount(
      { items: [1, 2, 3], offset: 0, limit: 25, has_more: true },
      7,
    );
    assert.equal(filtered?.value, "≥7");
    const none = pageCount(
      { items: [], offset: 0, limit: 25, has_more: true },
      0,
    );
    assert.equal(none?.value, "Partial");
  });

  it("date range helpers use UTC and reject invalid ranges", () => {
    assert.equal(startDateToSince(""), undefined);
    assert.equal(startDateToSince("not-a-date"), undefined);
    assert.equal(startDateToSince("2026-01-05"), "2026-01-05T00:00:00.000Z");
    assert.equal(
      isValidDateRange({ startDate: "2026-02-01", endDate: "2026-01-01" }),
      false,
    );
    assert.equal(isValidDateRange({ startDate: "", endDate: "" }), true);
    assert.equal(
      isWithinDateRange("2026-01-10T23:00:00-05:00", {
        startDate: "2026-01-11",
        endDate: "2026-01-11",
      }),
      true, // 2026-01-11T04:00Z is within the UTC day
    );
    assert.equal(
      isWithinDateRange(undefined, { startDate: "", endDate: "" }),
      true,
    );
    assert.equal(
      isWithinDateRange(undefined, { startDate: "2026-01-01", endDate: "" }),
      false,
    );
  });

  it("countByDay buckets by UTC date and respects bounds", () => {
    const points = countByDay(
      [
        event({ occurred_at: "2026-01-10T01:00:00Z" }),
        event({ occurred_at: "2026-01-10T23:59:59Z" }),
        event({ occurred_at: "2026-01-11T00:00:00Z" }),
        event({ occurred_at: "bad-date" }),
      ],
      (e) => e.occurred_at,
      { startDate: "2026-01-10", endDate: "2026-01-10" },
    );
    assert.deepEqual(points, [{ label: "2026-01-10", value: 2 }]);
  });

  it("sumByCategory and countedKinds aggregate only known values", () => {
    const items = [
      event({ kind: "security.assessed" }),
      event({ kind: "security.blocked" }),
      event({ kind: "service.failed" }),
    ];
    const dist = sumByCategory(items, (e) => e.kind, [
      { key: "security.assessed", label: "A", tone: "info" },
      { key: "service.failed", label: "F", tone: "critical" },
    ] as const);
    assert.deepEqual(
      dist.map((d) => d.value),
      [1, 1],
    );
    assert.equal(countedKinds(items, ["security.blocked"]), 1);
    assert.equal(countedKinds(items, ["agent.started"]), 0);
  });

  it("assessmentsByRiskCategory maps UNKNOWN explicitly", () => {
    const dist = assessmentsByRiskCategory([
      { explanation: { category: "HIGH" } },
      { explanation: { category: "UNKNOWN" } },
    ] as never);
    assert.equal(dist.find((d) => d.label === "High")?.value, 1);
    assert.equal(dist.find((d) => d.label === "Unknown")?.value, 1);
  });

  it("latestEventsByProducer keeps newest service event per producer", () => {
    const rows = latestEventsByProducer([
      event({
        producer: "monitor",
        kind: "service.healthy",
        occurred_at: "2026-01-01T00:00:00Z",
      }),
      event({
        producer: "monitor",
        kind: "service.failed",
        occurred_at: "2026-01-02T00:00:00Z",
      }),
      event({
        producer: "gateway",
        kind: "security.assessed",
        occurred_at: "2026-01-03T00:00:00Z",
      }),
    ]);
    assert.equal(rows.length, 1);
    assert.equal(rows[0][1].kind, "service.failed");
  });
});

describe("event model — severity, category, search, export", () => {
  it("severityForKind mirrors the documented mapping", () => {
    assert.equal(severityForKind("service.failed"), "error");
    assert.equal(severityForKind("security.blocked"), "warning");
    assert.equal(severityForKind("authorization.denied"), "warning");
    assert.equal(severityForKind("privacy.blocked"), "warning");
    assert.equal(severityForKind("approval.requested"), "warning");
    assert.equal(severityForKind("security.assessed"), "info");
    assert.equal(severityForKind("service.healthy"), "info");
  });

  it("categoryForKind derives category from kind prefix", () => {
    assert.equal(categoryForKind("privacy.blocked"), "privacy");
    assert.equal(categoryForKind("agent.started"), "agent");
  });

  it("eventKey prefers event_id and falls back deterministically", () => {
    const withId = monitored("security.assessed");
    assert.equal(eventKey(withId), EVENT_ID);
    const noId = asMonitoredEvent(
      event({ kind: "service.healthy", occurred_at: "2026-01-10T00:00:00Z" }),
    );
    assert.equal(
      eventKey(noId),
      `${CORR}:${SUBJ}:service.healthy:2026-01-10T00:00:00Z`,
    );
  });

  it("eventTimeBounds handles presets and custom ranges", () => {
    const now = Date.parse("2026-01-10T12:00:00Z");
    const hour = eventTimeBounds("1h", "", "", now);
    assert.equal(hour.since, "2026-01-10T11:00:00.000Z");
    const custom = eventTimeBounds("custom", "2026-01-05", "2026-01-06", now);
    assert.equal(custom.since, "2026-01-05T00:00:00.000Z");
    assert.equal(custom.fromDay, "2026-01-05");
    assert.equal(eventTimeBounds("bogus", "", "", now).since, undefined);
  });

  it("matchesEventSearch covers ids, refs and classification", () => {
    const item = monitored("authorization.denied");
    assert.equal(matchesEventSearch(item, ""), true);
    assert.equal(matchesEventSearch(item, "denied"), true);
    assert.equal(matchesEventSearch(item, ORG.slice(0, 8)), true);
    assert.equal(matchesEventSearch(item, "nonexistent"), false);
  });

  it("toSafeCsv emits contract columns and escapes formula cells", () => {
    const csv = toSafeCsv([monitored("service.failed")]);
    const [header, row] = csv.split("\r\n");
    assert.ok(header.includes("occurred_at") && header.includes("transport"));
    assert.ok(row.includes("live") === false); // historical default
    assert.ok(row.includes("historical"));
    const evil = asMonitoredEvent(
      event({ producer: "=HYPERLINK(1)" as never, kind: "agent.started" }),
    );
    const evilCsv = toSafeCsv([evil]);
    assert.ok(evilCsv.includes("\"'=HYPERLINK"));
  });

  it("fromLiveFrame carries frame severity and category", () => {
    const frame = {
      type: "dashboard.event",
      severity: "warning",
      category: "security",
      event: event({ kind: "security.blocked", event_id: EVENT_ID }),
    } as never;
    const item = fromLiveFrame(frame);
    assert.equal(item.transport, "live");
    assert.equal(item.severity, "warning");
    assert.equal(item.category, "security");
  });
});

describe("audit model — honest category coverage", () => {
  const auditRow = {
    id: "a1",
    audit_ref: "ref-1",
    event_id: EVENT_ID,
    created_at: "2026-01-10T00:00:00Z",
  } as AuditRecord;

  it("availableCategories only lists kinds the vocabulary supports", () => {
    const ids = availableCategories.map((c) => c.id);
    assert.deepEqual(ids.sort(), [
      "agent",
      "authorization",
      "privacy",
      "service",
    ]);
    // unpublished domains are documented as unavailable, not faked
    for (const missing of [
      "authentication",
      "permissions",
      "policy",
      "mcp",
      "human",
      "integrity",
    ]) {
      assert.equal(ids.includes(missing as never), false);
      assert.ok(categories.some((c) => c.id === missing));
    }
  });

  it("categoryOf and decisionKind map only known event kinds", () => {
    assert.equal(
      categoryOf(event({ kind: "authorization.denied" })),
      "authorization",
    );
    assert.equal(
      decisionKind(event({ kind: "authorization.allowed" })),
      "allowed",
    );
    assert.equal(decisionKind(event({ kind: "security.assessed" })), undefined);
    assert.equal(categoryOf(undefined), undefined);
  });

  it("eventIndex is case-insensitive on event_id", () => {
    const idx = eventIndex([event({ event_id: EVENT_ID })]);
    assert.equal(idx.get(EVENT_ID.toLowerCase())?.kind, "security.assessed");
    assert.equal(idx.get("nope"), undefined);
  });

  it("sameId compares case-insensitively", () => {
    assert.equal(sameId("ABC", "abc"), true);
    assert.equal(sameId("ABC", "abd"), false);
  });

  it("matchesAudit applies every active filter", () => {
    const ev = event({ kind: "authorization.denied", correlation_id: CORR });
    const base = {
      search: "",
      correlation: "",
      category: "all",
      decision: "all",
      until: "",
    };
    assert.equal(matchesAudit(auditRow, ev, base), true);
    assert.equal(
      matchesAudit(auditRow, ev, { ...base, category: "authorization" }),
      true,
    );
    assert.equal(
      matchesAudit(auditRow, ev, { ...base, category: "agent" }),
      false,
    );
    assert.equal(
      matchesAudit(auditRow, ev, { ...base, decision: "denied" }),
      true,
    );
    assert.equal(
      matchesAudit(auditRow, ev, { ...base, decision: "allowed" }),
      false,
    );
    assert.equal(
      matchesAudit(auditRow, ev, { ...base, search: "ref-1" }),
      true,
    );
    assert.equal(matchesAudit(auditRow, ev, { ...base, search: "zzz" }), false);
    assert.equal(
      matchesAudit(auditRow, ev, { ...base, until: "2026-01-09" }),
      false,
    );
    assert.equal(
      matchesAudit(auditRow, ev, { ...base, until: "2026-01-10" }),
      true,
    );
    assert.equal(
      matchesAudit(auditRow, ev, { ...base, correlation: CORR.slice(0, 8) }),
      true,
    );
  });
});

describe("report catalog and export honesty", () => {
  it("templates declare live/archive/unavailable modes truthfully", () => {
    const mcp = templates.find((t) => t.id === "mcp");
    assert.equal(mcp?.mode, "unavailable");
    assert.match(mcp?.note ?? "", /no MCP event or registry report source/i);
    const modes = new Set(templates.map((t) => t.mode));
    assert.deepEqual([...modes].sort(), ["archive", "live", "unavailable"]);
    for (const t of templates) {
      assert.ok(t.id && t.title && t.path.startsWith("/"));
    }
  });

  it("reportMetadata surfaces provenance fields and nulls", () => {
    const report: ReportSnapshot = {
      templateId: "security",
      title: "Security operations summary",
      generatedAt: "2026-01-10T00:00:00Z",
      organization: { id: ORG, name: "Acme Synthetic" },
      reportingPeriod: "2026-01-01..2026-01-10",
      freshness: "live",
      subtitle: "sub",
      source: "Gateway",
      designation: "live",
      coverage: "page",
      columns: ["a"],
      rows: [["x"]],
      limitations: ["lim"],
    };
    const meta = Object.fromEntries(reportMetadata(report));
    assert.equal(meta["Organization"], "Acme Synthetic");
    assert.equal(meta["Model version"], null);
    assert.equal(meta["Report"], "Security operations summary");
    const noOrg = { ...report, organization: null };
    assert.equal(
      Object.fromEntries(reportMetadata(noOrg))["Organization"],
      "Not applicable",
    );
  });

  it("buildReportArchive produces an index over committed archives", () => {
    const archive = buildReportArchive();
    assert.equal(typeof archive, "object");
    for (const options of Object.values(archive)) {
      for (const opt of options ?? []) {
        assert.ok(opt.id && opt.label && opt.designation);
      }
    }
  });
});

describe("explanation contract — advisory-only enforcement", () => {
  const base = {
    schema_version: "1.0.0",
    method_version: "1.0.0",
    versions: { schema_version: "1.0.0", method_version: "1.0.0" },
    explanation_id: "55555555-5555-4555-8555-555555555555",
    generated_at: "2026-01-10T00:00:00Z",
    kind: "local_prediction",
    subject_id: "synthetic-subject",
    model: { model_id: "m1", model_version: "v1" },
    score: { label: "risk", value: 0.4, baseline: 0.2 },
    confidence: { value: 0.8, tier: "moderate", coverage: 0.9 },
    uncertainty: {
      score: 0.1,
      tier: "low",
      reasons: [],
      interpretation: "low",
    },
    summary: {
      headline: "h",
      narrative: "n",
      top_factors: [],
      review_recommended: false,
      caveats: [],
    },
    evidence: [],
    charts: [],
    provenance: {},
    state: {
      degraded: false,
      timeout_reached: false,
      cache_hit: false,
      elapsed_ms: 1,
    },
    explanation_hash: `sha256:${"a".repeat(64)}`,
    association_only: true,
    causal_claim: false,
    advisory: true,
    authorization_effect: "none",
    limitations: [],
  };

  it("accepts a well-formed advisory explanation", () => {
    assert.equal(ExplanationViewSchema.safeParse(base).success, true);
  });

  it("rejects causal claims, non-advisory flags and authz effects", () => {
    for (const patch of [
      { causal_claim: true },
      { advisory: false },
      { authorization_effect: "grant" },
      { association_only: false },
      { explanation_hash: "md5:abc" },
    ]) {
      assert.equal(
        ExplanationViewSchema.safeParse({ ...base, ...patch }).success,
        false,
        JSON.stringify(patch),
      );
    }
  });

  it("bounds evidence and message sizes", () => {
    const big = Array.from({ length: 101 }, (_, i) => ({
      evidence_id: `e${i}`,
      label: "x",
      kind: "detector",
      contribution: 0,
      abs_contribution: 0,
      share: 0,
      direction: "neutral",
      confidence: 0,
      rank: i + 1,
      bucket: "low",
      available: true,
      description: "d",
    }));
    assert.equal(
      ExplanationViewSchema.safeParse({ ...base, evidence: big }).success,
      false,
    );
  });
});

describe("benchmark measurement honesty", () => {
  it("measured() drops missing, sentinel and out-of-range values", () => {
    assert.equal(measured(undefined), undefined);
    assert.equal(measured(-1), undefined);
    assert.equal(measured(Number.NaN), undefined);
    assert.equal(measured(-0.5), undefined);
    assert.deepEqual(measured(12.5), { value: 12.5 });
    assert.deepEqual(measured(-3, true), { value: -3 });
  });
});

describe("privacy-safe presentation", () => {
  it("maskedEmail hides local part and handles missing email", () => {
    assert.equal(maskedEmail(undefined), "Email unavailable");
    assert.equal(maskedEmail("not-an-email"), "Email withheld");
    assert.equal(maskedEmail("user@example.com"), "•••@•••");
  });

  it("spreadsheetCell neutralizes formula injection and quotes CSV", () => {
    for (const evil of ["=cmd", "+1+1", "-2+3", "@ref", "\tTabbed", "\nLine"]) {
      const cell = spreadsheetCell(evil);
      assert.ok(cell.startsWith("\"'"), cell);
    }
    assert.equal(spreadsheetCell('say "hi"'), '"say ""hi"""');
    assert.equal(spreadsheetCell(null), '""');
    assert.equal(spreadsheetCell(42), '"42"');
  });
});

describe("notification mapping", () => {
  const session = {
    sessionId: "sess-1",
    activeOrganizationId: ORG,
  } as never;

  it("notificationScope binds session and organization", () => {
    assert.equal(notificationScope(session), `sess-1:${ORG}`);
  });

  it("notificationForFrame maps known kinds and ignores unknown", () => {
    const frame = {
      type: "dashboard.event",
      severity: "warning",
      category: "security",
      event: {
        event_id: EVENT_ID,
        kind: "authorization.denied",
        occurred_at: "2026-01-10T00:00:00Z",
      },
    } as never;
    const note = notificationForFrame(frame, "scope-1");
    assert.equal(note?.category, "security");
    assert.equal(note?.tone, "warning");
    assert.equal(note?.scope, "scope-1");
    assert.ok(note?.href.includes("event="));
    const unknown = {
      type: "dashboard.event",
      severity: "info",
      category: "security",
      event: {
        event_id: EVENT_ID,
        kind: "mystery.kind",
        occurred_at: "2026-01-10T00:00:00Z",
      },
    } as never;
    assert.equal(notificationForFrame(unknown, "scope-1"), undefined);
  });
});
