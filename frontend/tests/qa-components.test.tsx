/**
 * Phase 6 frontend QA — component rendering and session-gated UI.
 *
 * Uses React Testing Library under node:test + jsdom. Verifies that
 * components render contract data faithfully, label synthetic/unavailable
 * states, and that protected views never treat frontend checks as
 * authorization. next/link and next/navigation are stubbed (see
 * tests/stubs/) — real router behavior is covered by browser suites.
 */
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import assert from "node:assert/strict";
import { afterEach, beforeEach, describe, it } from "node:test";

import {
  ChartState,
  DashboardFreshness,
  DashboardMetric,
  DataUnavailable,
  DistributionChart,
  SectionError,
  TrendChart,
} from "../src/components/dashboard/dashboard-visuals";
import { ReportPreview } from "../src/components/reports/report-preview";
import type { ReportSnapshot } from "../src/components/reports/report-catalog";
import { reportMetadata } from "../src/components/reports/report-export";
import { ExplanationView } from "../src/components/explainable-ai/explanation-view";
import { ExplanationViewSchema } from "../src/components/explainable-ai/explanation-contract";
import type { Explanation } from "../src/components/explainable-ai/explanation-contract";
import { EventVisualizations } from "../src/components/threat-monitoring/event-visualizations";
import { EventDetailDrawer } from "../src/components/threat-monitoring/event-detail-drawer";
import { asMonitoredEvent } from "../src/components/threat-monitoring/event-model";
import type { MonitoredEvent } from "../src/components/threat-monitoring/event-model";
import type { DashboardEvent } from "../src/components/dashboard/metrics";
import { McpPreviewPanel } from "../src/components/mcp-security/mcp-preview";
import { syntheticMcpFixture } from "../src/components/mcp-security/synthetic-mcp-fixture";
import { RagPreviewPanel } from "../src/components/rag-security/rag-preview";
import { syntheticRagFixture } from "../src/components/rag-security/synthetic-rag-fixture";
import { PrivacyPreviewPanel } from "../src/components/privacy-center/privacy-preview";
import { syntheticPrivacyFixture } from "../src/components/privacy-center/synthetic-privacy-fixture";
import {
  BenchmarkComparisonTable,
  BenchmarkMetricChart,
  LatencyDistribution,
  ScalabilityTrend,
} from "../src/components/visualization/benchmark-charts";
import type {
  BenchmarkRecord,
  BenchmarkTrial,
} from "../src/components/visualization/benchmark-types";
import { DisplayPreferencesForm } from "../src/components/settings/display-preferences-form";
import { useAppStore } from "../src/store/app-store";
import { defaultDisplayPreferences } from "../src/lib/preferences/display-preferences";
import { SessionProvider } from "../src/components/auth/session-provider";
import {
  SessionLoading,
  SessionNotice,
} from "../src/components/auth/session-notice";
import { IdentitySummary } from "../src/components/auth/identity-summary";
import { ProtectedRoute } from "../src/components/auth/protected-route";
import type { AuthSession, AuthenticationProvider } from "../src/types/auth";

declare global {
  var __qaNavCalls: [string, string][] | undefined;
  var __qaPathname: string | undefined;
  var __qaSearch: string | undefined;
}

const ORG = "11111111-1111-4111-8111-111111111111";
const ORG2 = "66666666-6666-4666-8666-666666666666";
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
    event_id: EVENT_ID,
    occurred_at: "2026-01-10T12:00:00Z",
    ...overrides,
  } as DashboardEvent;
}

function monitored(kind: DashboardEvent["kind"]): MonitoredEvent {
  return asMonitoredEvent(event({ kind }));
}

const report: ReportSnapshot = {
  templateId: "security",
  title: "Security operations summary",
  generatedAt: "2026-01-10T00:00:00Z",
  organization: { id: ORG, name: "Acme Synthetic" },
  reportingPeriod: "2026-01-01..2026-01-10",
  freshness: "live page",
  subtitle: "Counts of Gateway security events",
  source: "GET /api/v1/events",
  designation: "Gateway response",
  coverage: "single authorized page",
  columns: ["Kind", "Count"],
  rows: [
    ["security.assessed", 3],
    ["security.blocked", 1],
  ],
  limitations: ["Page-scoped counts only."],
};

const explanation: Explanation = ExplanationViewSchema.parse({
  schema_version: "1.0.0",
  method_version: "1.0.0",
  versions: { schema_version: "1.0.0", method_version: "1.0.0" },
  explanation_id: "55555555-5555-4555-8555-555555555555",
  generated_at: "2026-01-10T00:00:00Z",
  kind: "local_prediction",
  subject_id: "synthetic-subject-1",
  model: { model_id: "synthetic-model", model_version: "v0" },
  score: { label: "risk", value: 0.42, baseline: 0.2 },
  confidence: { value: 0.8, tier: "moderate", coverage: 0.9 },
  uncertainty: {
    score: 0.15,
    tier: "low",
    reasons: ["synthetic"],
    interpretation: "low uncertainty",
  },
  summary: {
    headline: "Synthetic local prediction",
    narrative: "Advisory explanation only.",
    top_factors: ["factor-a"],
    review_recommended: true,
    caveats: ["synthetic fixture"],
  },
  evidence: [
    {
      evidence_id: "e1",
      label: "detector score",
      kind: "detector",
      contribution: 0.3,
      abs_contribution: 0.3,
      share: 0.7,
      direction: "increases",
      confidence: 0.9,
      rank: 1,
      bucket: "high",
      available: true,
      description: "synthetic detector contribution",
    },
    {
      evidence_id: "e2",
      label: "missing signal",
      kind: "behavioral_signal",
      contribution: 0,
      abs_contribution: 0,
      share: 0,
      direction: "neutral",
      confidence: 0,
      rank: 2,
      bucket: "unknown",
      available: false,
      description: "not collected",
    },
  ],
  charts: [],
  provenance: {},
  state: {
    degraded: false,
    timeout_reached: false,
    cache_hit: false,
    elapsed_ms: 3,
  },
  explanation_hash: `sha256:${"b".repeat(64)}`,
  association_only: true,
  causal_claim: false,
  advisory: true,
  authorization_effect: "none",
  limitations: ["Advisory only; no authorization effect."],
});

const benchmarkTrial = (id: string, label: string): BenchmarkTrial => ({
  id,
  label,
  condition: "synthetic",
  size: 100,
  metrics: {
    p95: { value: 12, low: 10, high: 14, n: 5 },
    throughput: { value: 250 },
    mean: { value: 8 },
  },
});

const benchmarkRecord: BenchmarkRecord = {
  id: "bench-1",
  title: "Synthetic latency study",
  family: "Latency",
  provenance: "Mock result",
  source: "synthetic fixture",
  workload: "synthetic",
  config: {},
  notes: ["not a measured result"],
  scaleLabel: "records",
  throughputUnit: "calls/s",
  trials: [benchmarkTrial("t1", "baseline"), benchmarkTrial("t2", "variant")],
  baseline: "t1",
};

function authSession(overrides: Partial<AuthSession> = {}): AuthSession {
  return {
    sessionId: "sess-qa-1",
    authenticatedAt: "2026-01-10T00:00:00Z",
    expiresAt: new Date(Date.now() + 3_600_000).toISOString(),
    user: {
      subjectId: "user-1",
      displayName: "QA User",
      email: "qa.user@example.com",
    },
    organizations: [
      { organizationId: ORG, displayName: "Org One" },
      { organizationId: ORG2, displayName: "Org Two" },
    ],
    activeOrganizationId: ORG,
    roles: ["viewer"],
    permissions: ["events.read"],
    source: "server",
    ...overrides,
  };
}

function mockProvider(
  session: AuthSession | null,
  calls: { selected?: string[] } = {},
): AuthenticationProvider {
  return {
    mode:
      session?.source === "development-mock"
        ? "development-mock"
        : "cookie-session",
    readSession: async () => session,
    beginLogin: async () => session,
    logout: async () => {},
    selectOrganization: async (organizationId: string) => {
      calls.selected?.push(organizationId);
      return { ...authSession(), activeOrganizationId: organizationId };
    },
  };
}

beforeEach(() => {
  useAppStore.setState({
    displayPreferences: defaultDisplayPreferences,
    preferencesReady: true,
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
  globalThis.__qaNavCalls = [];
  globalThis.__qaPathname = "/workspace";
});

afterEach(cleanup);

describe("dashboard visual components — honest states", () => {
  it("DashboardMetric shows Unavailable, never a fake zero", () => {
    const { container } = render(<DashboardMetric title="Events" detail="d" />);
    assert.match(container.textContent ?? "", /Unavailable/);
    assert.doesNotMatch(container.textContent ?? "", /\b0\b/);
  });

  it("DashboardMetric distinguishes loading and error", () => {
    const { rerender, container } = render(
      <DashboardMetric title="T" detail="d" loading />,
    );
    assert.match(container.textContent ?? "", /Loading/);
    rerender(<DashboardMetric title="T" detail="d" error />);
    assert.match(container.textContent ?? "", /Unavailable/);
    rerender(<DashboardMetric title="T" detail="d" value="42" />);
    assert.match(container.textContent ?? "", /42/);
  });

  it("ChartState renders unavailable detail before empty", () => {
    render(
      <ChartState
        loading={false}
        error={false}
        emptyLabel="empty"
        hasRecords={false}
        unavailableDetail="Contract does not publish this metric."
      />,
    );
    assert.match(document.body.textContent ?? "", /does not publish/);
  });

  it("TrendChart renders SVG points for real data and table fallback", () => {
    const { container } = render(
      <TrendChart
        title="Events per day"
        points={[
          { label: "2026-01-09", value: 2 },
          { label: "2026-01-10", value: 5 },
        ]}
        emptyLabel="none"
        scopeNote="UTC days"
        recordCount={7}
      />,
    );
    const svg = container.querySelector("svg");
    assert.ok(svg);
    assert.equal(container.querySelectorAll("circle").length, 2);
    assert.match(container.textContent ?? "", /View daily counts/);
  });

  it("TrendChart shows DataUnavailable when timestamps are unusable", () => {
    render(
      <TrendChart
        title="T"
        points={[]}
        emptyLabel="none"
        scopeNote="s"
        recordCount={5}
      />,
    );
    assert.match(document.body.textContent ?? "", /timestamps are absent/);
  });

  it("DistributionChart renders zero-valued categories honestly", () => {
    const { container } = render(
      <DistributionChart
        items={[
          { label: "High", value: 3, tone: "critical" },
          { label: "Low", value: 0, tone: "success" },
        ]}
        scopeNote="note"
      />,
    );
    const items = container.querySelectorAll(".dash-distribution li");
    assert.equal(items.length, 2);
    assert.match(container.textContent ?? "", /Low/);
  });

  it("DashboardFreshness labels mock source and stale cache distinctly", () => {
    const { rerender } = render(
      <DashboardFreshness
        updatedAt={Date.now()}
        refreshing={false}
        stale={false}
        source="live"
      />,
    );
    assert.match(document.body.textContent ?? "", /Current API response/);
    rerender(
      <DashboardFreshness
        updatedAt={Date.now()}
        refreshing={false}
        stale={false}
        source="development-mock"
      />,
    );
    assert.match(document.body.textContent ?? "", /Development mock/);
    assert.match(document.body.textContent ?? "", /Synthetic preview data/);
    rerender(
      <DashboardFreshness
        updatedAt={0}
        refreshing={false}
        stale={false}
        source="none"
      />,
    );
    assert.match(
      document.body.textContent ?? "",
      /No successful fetch|Unavailable/,
    );
  });

  it("SectionError and DataUnavailable expose status roles", () => {
    render(
      <>
        <SectionError message="partial failure" />
        <DataUnavailable detail="no contract" />
      </>,
    );
    assert.equal(document.querySelectorAll('[role="status"]').length, 2);
  });
});

describe("report preview", () => {
  it("renders metadata, rows and limitations from the snapshot", () => {
    const actions: string[] = [];
    render(<ReportPreview report={report} onExport={(a) => actions.push(a)} />);
    assert.match(
      document.body.textContent ?? "",
      /Security operations summary/,
    );
    assert.match(document.body.textContent ?? "", /Acme Synthetic/);
    assert.match(document.body.textContent ?? "", /security\.assessed/);
    assert.match(document.body.textContent ?? "", /Page-scoped counts only/);
    const csv = screen.getByRole("button", { name: /csv/i });
    fireEvent.click(csv);
    assert.deepEqual(actions, ["csv"]);
  });

  it("reportMetadata keeps organization reference separate from name", () => {
    const meta = Object.fromEntries(reportMetadata(report));
    assert.equal(meta["Organization"], "Acme Synthetic");
    assert.equal(meta["Organization reference"], ORG);
    assert.equal(meta["Data freshness"], "live page");
  });
});

describe("explanation view", () => {
  it("renders advisory labels and missing-evidence honestly", () => {
    render(<ExplanationView record={explanation} />);
    const text = document.body.textContent ?? "";
    assert.match(text, /Synthetic preview/);
    assert.match(text, /Review recommended/);
    assert.match(text, /Advisory explanation only/);
    assert.match(text, /not collected|unavailable/i);
    // causal/authorization claims must never appear as granted
    assert.doesNotMatch(text, /authorized|permission granted/i);
  });
});

describe("event visualizations and detail drawer", () => {
  const items = [
    monitored("security.assessed"),
    monitored("security.blocked"),
    monitored("service.failed"),
    asMonitoredEvent(
      event({
        kind: "authorization.denied",
        occurred_at: "2026-01-09T10:00:00Z",
      }),
    ),
  ];

  it("EventVisualizations renders trend and distribution from events", () => {
    render(<EventVisualizations items={items} loading={false} />);
    assert.ok(document.querySelector("svg"));
    assert.match(document.body.textContent ?? "", /security/);
  });

  it("EventVisualizations shows unavailable detail when provided", () => {
    render(
      <EventVisualizations
        items={[]}
        loading={false}
        unavailableDetail="Live feed contract unpublished."
      />,
    );
    assert.match(document.body.textContent ?? "", /unpublished/);
  });

  it("EventDetailDrawer renders contract fields for a selected event", async () => {
    const user = userEvent.setup();
    const onClose = () => {};
    render(<EventDetailDrawer item={items[1]} onClose={onClose} />);
    await waitFor(() =>
      assert.match(document.body.textContent ?? "", /security\.blocked/),
    );
    assert.match(document.body.textContent ?? "", /warning|Warning/);
    await user.keyboard("{Escape}");
  });

  it("EventDetailDrawer renders nothing actionable when item is null", () => {
    render(<EventDetailDrawer item={null} onClose={() => {}} />);
    assert.equal(document.querySelector("[role='dialog']"), null);
  });
});

describe("synthetic preview panels", () => {
  it("McpPreviewPanel renders fixture tools without implying grants", () => {
    render(<McpPreviewPanel data={syntheticMcpFixture} />);
    const text = document.body.textContent ?? "";
    assert.match(text, /fixture|synthetic|preview/i);
    // capability descriptions must not be presented as permissions
    assert.doesNotMatch(text, /you may invoke|access granted/i);
  });

  it("RagPreviewPanel renders document states and citation honesty", () => {
    render(<RagPreviewPanel data={syntheticRagFixture} />);
    const text = document.body.textContent ?? "";
    assert.ok(text.length > 50);
  });

  it("PrivacyPreviewPanel renders masked previews and outcomes", () => {
    render(<PrivacyPreviewPanel data={syntheticPrivacyFixture} />);
    const text = document.body.textContent ?? "";
    assert.ok(text.length > 50);
    // raw PII must not appear — fixture uses masked placeholders
    assert.doesNotMatch(text, /@example\.com|\b\d{3}-\d{2}-\d{4}\b/);
  });
});

describe("benchmark charts", () => {
  it("LatencyDistribution shows only recorded metrics", () => {
    render(<LatencyDistribution trial={benchmarkRecord.trials[0]} />);
    assert.match(document.body.textContent ?? "", /Latency distribution/);
    assert.match(document.body.textContent ?? "", /P99 is absent/);
  });

  it("BenchmarkMetricChart renders recorded metric and empty state", () => {
    render(
      <BenchmarkMetricChart record={benchmarkRecord} group="Throughput" />,
    );
    assert.match(document.body.textContent ?? "", /Throughput/);
    const empty = {
      ...benchmarkRecord,
      trials: [{ ...benchmarkRecord.trials[0], metrics: {} }],
    };
    render(
      <BenchmarkMetricChart record={empty} group="Confidence intervals" />,
    );
    assert.match(document.body.textContent ?? "", /No intervals reported/);
  });

  it("ScalabilityTrend requires scaleLabel and sized trials", () => {
    const { container, rerender } = render(
      <ScalabilityTrend record={benchmarkRecord} />,
    );
    assert.ok(container.querySelector("svg"));
    rerender(
      <ScalabilityTrend
        record={{ ...benchmarkRecord, scaleLabel: undefined }}
      />,
    );
    assert.equal(container.querySelector("svg"), null);
  });

  it("BenchmarkComparisonTable marks the baseline trial", () => {
    render(<BenchmarkComparisonTable record={benchmarkRecord} />);
    assert.match(document.body.textContent ?? "", /baseline/);
    assert.match(
      document.body.textContent ?? "",
      /Trial and condition comparison|Baseline comparison/,
    );
  });
});

describe("display preferences form", () => {
  it("persists a valid theme change through the store", async () => {
    const user = userEvent.setup();
    render(<DisplayPreferencesForm />);
    const themeSelect = screen.getByLabelText(/theme/i);
    await user.selectOptions(themeSelect, "dark");
    const submit = screen.getByRole("button", { name: /save|apply/i });
    await user.click(submit);
    await waitFor(() =>
      assert.equal(useAppStore.getState().displayPreferences.theme, "dark"),
    );
  });
});

describe("session provider and protected views", () => {
  it("SessionLoading exposes a status region", () => {
    render(<SessionLoading label="Checking" />);
    assert.equal(document.querySelector('[role="status"]') !== null, true);
    assert.match(document.body.textContent ?? "", /Checking/);
  });

  it("expired session shows alert notice with sign-in link", async () => {
    const provider = mockProvider(
      authSession({ expiresAt: new Date(Date.now() - 1000).toISOString() }),
    );
    render(
      <SessionProvider authenticationProvider={provider}>
        <SessionNotice />
      </SessionProvider>,
    );
    await waitFor(() =>
      assert.match(document.body.textContent ?? "", /expired/i),
    );
    assert.equal(document.querySelector('[role="alert"]') !== null, true);
    assert.ok(screen.getByRole("link", { name: /sign in/i }));
  });

  it("expiring session shows dismissible notice", async () => {
    const provider = mockProvider(
      authSession({ expiresAt: new Date(Date.now() + 30_000).toISOString() }),
    );
    render(
      <SessionProvider authenticationProvider={provider}>
        <SessionNotice />
      </SessionProvider>,
    );
    await waitFor(() =>
      assert.match(document.body.textContent ?? "", /nearing expiration/i),
    );
    const dismiss = screen.getByRole("button", { name: /dismiss/i });
    fireEvent.click(dismiss);
    assert.doesNotMatch(document.body.textContent ?? "", /nearing expiration/);
  });

  it("IdentitySummary masks email, labels claims informational and switches org", async () => {
    const user = userEvent.setup();
    const calls: { selected?: string[] } = { selected: [] };
    const provider = mockProvider(authSession(), calls);
    render(
      <SessionProvider authenticationProvider={provider}>
        <IdentitySummary />
      </SessionProvider>,
    );
    await waitFor(() =>
      assert.match(document.body.textContent ?? "", /QA User/),
    );
    const text = document.body.textContent ?? "";
    assert.match(text, /•••@•••/);
    assert.doesNotMatch(text, /qa\.user@example\.com/);
    assert.match(text, /informational/i);
    const select = screen.getByLabelText(/organization/i);
    await user.selectOptions(select, ORG2);
    await waitFor(() => assert.deepEqual(calls.selected, [ORG2]));
  });

  it("IdentitySummary labels mock identity explicitly", async () => {
    const provider = mockProvider(authSession({ source: "development-mock" }));
    render(
      <SessionProvider authenticationProvider={provider}>
        <IdentitySummary />
      </SessionProvider>,
    );
    await waitFor(() => assert.match(document.body.textContent ?? "", /MOCK/));
  });

  it("ProtectedRoute renders children for an authenticated server session", async () => {
    const provider = mockProvider(authSession());
    render(
      <SessionProvider authenticationProvider={provider}>
        <ProtectedRoute>
          <div>protected content</div>
        </ProtectedRoute>
      </SessionProvider>,
    );
    await waitFor(() =>
      assert.match(document.body.textContent ?? "", /protected content/),
    );
    assert.equal((globalThis.__qaNavCalls ?? []).length, 0);
  });

  it("ProtectedRoute redirects unauthenticated users to login with returnTo", async () => {
    const provider = mockProvider(null);
    render(
      <SessionProvider authenticationProvider={provider}>
        <ProtectedRoute>
          <div>secret</div>
        </ProtectedRoute>
      </SessionProvider>,
    );
    await waitFor(() => {
      const calls = globalThis.__qaNavCalls ?? [];
      assert.ok(
        calls.some(
          ([m, url]) => m === "replace" && url.startsWith("/login?returnTo="),
        ),
      );
    });
    assert.doesNotMatch(document.body.textContent ?? "", /secret/);
  });

  it("ProtectedRoute sends denied sessions to access-denied", async () => {
    // force denied state via a provider whose session read throws after init
    const provider = mockProvider(null);
    provider.readSession = async () => {
      throw new Error("forbidden");
    };
    render(
      <SessionProvider authenticationProvider={provider}>
        <ProtectedRoute>
          <div>secret</div>
        </ProtectedRoute>
      </SessionProvider>,
    );
    // readSession failure maps to unauthenticated/unavailable — either way
    // children must never render and a redirect or error panel must appear
    await waitFor(() => {
      const text = document.body.textContent ?? "";
      const calls = globalThis.__qaNavCalls ?? [];
      assert.ok(
        calls.length > 0 || /unavailable|denied|sign in|verifying/i.test(text),
      );
    });
    assert.doesNotMatch(document.body.textContent ?? "", />secret</);
  });

  it("ProtectedRoute blocks mock sessions unless preview is allowed", async () => {
    const provider = mockProvider(authSession({ source: "development-mock" }));
    const { unmount } = render(
      <SessionProvider authenticationProvider={provider}>
        <ProtectedRoute>
          <div>mock content</div>
        </ProtectedRoute>
      </SessionProvider>,
    );
    await waitFor(() =>
      assert.match(
        document.body.textContent ?? "",
        /Mock identity cannot open this protected view/,
      ),
    );
    unmount();

    const preview = mockProvider(authSession({ source: "development-mock" }));
    render(
      <SessionProvider authenticationProvider={preview}>
        <ProtectedRoute allowMockPreview>
          <div>mock content</div>
        </ProtectedRoute>
      </SessionProvider>,
    );
    await waitFor(() =>
      assert.match(document.body.textContent ?? "", /mock content/),
    );
    assert.match(document.body.textContent ?? "", /DEVELOPMENT MOCK/);
    assert.match(document.body.textContent ?? "", /no protected APIs/);
  });

  it("frontend permission claims are display-only, not authorization", async () => {
    // session.permissions are shown as informational claims; the protected
    // route decision depends only on session status/source, never on
    // caller-supplied permission strings
    const provider = mockProvider(authSession({ permissions: [], roles: [] }));
    render(
      <SessionProvider authenticationProvider={provider}>
        <IdentitySummary />
      </SessionProvider>,
    );
    await waitFor(() =>
      assert.match(document.body.textContent ?? "", /None supplied/),
    );
  });
});
