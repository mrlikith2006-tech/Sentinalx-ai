/**
 * Phase 6 frontend QA — service-layer contracts.
 *
 * Exercises the same-origin authenticated transport, gateway collection
 * calls, global search scoping, live report assembly, Twin health probing,
 * and the development-mock adapter gate. All responses are synthetic
 * fixtures delivered through a stubbed global fetch.
 */
import assert from "node:assert/strict";
import { afterEach, beforeEach, describe, it } from "node:test";

import { ApiError } from "../src/lib/api/api-error";
import { AgentPageSchema } from "../src/lib/api/schemas";
import {
  authenticatedRequestSignal,
  setAuthenticatedRequestScope,
} from "../src/services/authenticated-fetch";
import { createDevelopmentMockApiClient } from "../src/services/development-mock-api";
import { readTwinHealth } from "../src/services/infrastructure-health";
import {
  isSearchUuid,
  readSearchCollection,
  searchCategories,
} from "../src/services/global-search";
import { loadReport } from "../src/services/report-sources";
import type { ReportRange } from "../src/services/report-sources";

const ORG = "11111111-1111-4111-8111-111111111111";
const OTHER_ORG = "99999999-9999-4999-8999-999999999999";
const REQUEST_ID = "77777777-7777-4777-8777-777777777777";
const AGENT_ID = "88888888-8888-4888-8888-888888888888";
const AGENT_REF = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const EVENT_ID = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";
const CORR = "cccccccc-cccc-4ccc-8ccc-cccccccccccc";
const SUBJ = "dddddddd-dddd-4ddd-8ddd-dddddddddddd";

const realFetch = globalThis.fetch;
let fetchCalls: { url: string; init?: RequestInit }[] = [];

function stubFetch(handler: (url: string) => unknown) {
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    fetchCalls.push({ url, init });
    const body = handler(url);
    return Response.json(body, { status: 200 });
  }) as typeof fetch;
}

function envelope(data: unknown) {
  return { data, request_id: REQUEST_ID };
}

function page(items: unknown[]) {
  return { items, offset: 0, limit: 25, has_more: false };
}

const agentItem = {
  id: AGENT_ID,
  created_at: "2026-01-10T00:00:00Z",
  agent_ref: AGENT_REF,
};

const eventItem = {
  correlation_id: CORR,
  organization_id: ORG,
  subject_ref: SUBJ,
  occurred_at: "2026-01-10T12:00:00Z",
  kind: "security.assessed",
  producer: "gateway",
  event_id: EVENT_ID,
};

beforeEach(() => {
  fetchCalls = [];
  setAuthenticatedRequestScope(true);
});

afterEach(() => {
  globalThis.fetch = realFetch;
  setAuthenticatedRequestScope(false);
});

describe("authenticated transport scope", () => {
  it("rejects requests without a verified session scope", async () => {
    setAuthenticatedRequestScope(false);
    stubFetch(() => envelope(page([])));
    // readTwinHealth wraps transport failures into a probe ApiError
    await assert.rejects(
      readTwinHealth(new AbortController().signal),
      (error: unknown) => error instanceof ApiError,
    );
    assert.equal(fetchCalls.length, 0);
  });

  it("rejects cross-origin and credential-bearing requests", async () => {
    const { authenticatedFetch } =
      await import("../src/services/authenticated-fetch");
    await assert.rejects(
      authenticatedFetch("https://evil.example.com/api", {}),
      /same-origin/,
    );
    await assert.rejects(
      authenticatedFetch("/api/v1/x", {
        headers: { Authorization: "Bearer token" },
      }),
      /session cookie/,
    );
  });

  it("aborted scope signal cancels in-flight protection", () => {
    const signal = authenticatedRequestSignal();
    assert.equal(signal.aborted, false);
    setAuthenticatedRequestScope(true); // rotates controller
    assert.equal(signal.aborted, true);
  });
});

describe("twin health probe", () => {
  it("returns parsed health with round-trip metadata", async () => {
    // the Twin probe reads the raw health document, not a Gateway envelope
    globalThis.fetch = (async (input: RequestInfo | URL) => {
      fetchCalls.push({ url: String(input) });
      return Response.json({
        status: "healthy",
        version: "0.1.0",
        uptime_seconds: 10,
        checks: { engine: true },
      });
    }) as typeof fetch;
    const result = await readTwinHealth(new AbortController().signal);
    assert.equal(result.data.status, "healthy");
    assert.equal(result.data.checks.engine, true);
    assert.equal(typeof result.roundTripMs, "number");
    assert.ok(result.receivedAt);
    assert.ok(fetchCalls[0].url.includes("/twin/health"));
  });

  it("rejects non-2xx responses as http errors", async () => {
    globalThis.fetch = (async () =>
      Response.json({ error: "no" }, { status: 503 })) as typeof fetch;
    await assert.rejects(
      readTwinHealth(new AbortController().signal),
      (error: unknown) => error instanceof ApiError && error.kind === "http",
    );
  });

  it("rejects schema-mismatched payloads", async () => {
    stubFetch(() => envelope({ status: "purple", version: "x" }));
    await assert.rejects(
      readTwinHealth(new AbortController().signal),
      (error: unknown) =>
        error instanceof ApiError && error.kind === "response-validation",
    );
  });
});

describe("global search", () => {
  it("searchCategories cover the approved surfaces with app routes", () => {
    const categories = searchCategories.map((c) => c[0]);
    for (const expected of [
      "agents",
      "events",
      "risk",
      "policies",
      "approvals",
      "audit",
      "experiments",
    ]) {
      assert.ok(categories.includes(expected as never), expected);
    }
    for (const [, , href] of searchCategories) {
      assert.ok(href.startsWith("/"));
    }
  });

  it("isSearchUuid validates uuid shape only", () => {
    assert.equal(isSearchUuid(AGENT_ID), true);
    assert.equal(isSearchUuid("not-a-uuid"), false);
    assert.equal(isSearchUuid(""), false);
  });

  it("agents search returns titled results scoped to live data", async () => {
    stubFetch(() => envelope(page([agentItem])));
    const results = await readSearchCollection(
      "agents",
      ORG,
      new AbortController().signal,
    );
    assert.equal(results.length, 1);
    assert.match(results[0].title, /Agent/);
    assert.equal(results[0].category, "agents");
    assert.equal(results[0].source, "Authorized Gateway reference");
    assert.ok(results[0].href.includes(AGENT_ID));
  });

  it("events search enforces organization scope on every row", async () => {
    stubFetch(() =>
      envelope(page([{ ...eventItem, organization_id: OTHER_ORG }])),
    );
    await assert.rejects(
      readSearchCollection("events", ORG, new AbortController().signal),
      (error: unknown) =>
        error instanceof ApiError &&
        (error as { code?: string }).code === "search_scope_mismatch",
    );
  });

  it("events search emits exact links for event ids", async () => {
    stubFetch(() => envelope(page([eventItem])));
    const results = await readSearchCollection(
      "events",
      ORG,
      new AbortController().signal,
    );
    assert.equal(results.length, 1);
    assert.equal(results[0].exact, true);
    assert.ok(results[0].href.includes(`event=${EVENT_ID}`));
  });
});

describe("live report assembly", () => {
  const range: ReportRange = { from: "", to: "" };

  it("agents report maps contract rows into report content", async () => {
    stubFetch(() => envelope(page([agentItem])));
    const report = await loadReport(
      "agents",
      ORG,
      range,
      new AbortController().signal,
    );
    assert.equal(report.columns[0], "Agent reference");
    assert.deepEqual(report.rows[0], [AGENT_REF, "2026-01-10T00:00:00Z"]);
    assert.match(report.limitations[0], /metadata only/i);
    assert.equal(report.source, "GET /api/v1/agents");
  });

  it("security report counts only selected event kinds", async () => {
    stubFetch(() =>
      envelope(
        page([
          eventItem,
          { ...eventItem, kind: "service.failed", event_id: EVENT_ID },
          { ...eventItem, kind: "agent.started", event_id: EVENT_ID },
        ]),
      ),
    );
    const report = await loadReport(
      "security",
      ORG,
      range,
      new AbortController().signal,
    );
    const row = report.rows.find((r) => r[0] === "security.assessed");
    assert.equal(row?.[1], 1);
    const failed = report.rows.find((r) => r[0] === "service.failed");
    assert.equal(failed?.[1], 1);
    // agent.started is not a security-report kind
    assert.equal(
      report.rows.some((r) => r[0] === "agent.started"),
      false,
    );
  });

  it("security report rejects cross-organization event payloads", async () => {
    stubFetch(() =>
      envelope(page([{ ...eventItem, organization_id: OTHER_ORG }])),
    );
    await assert.rejects(
      loadReport("security", ORG, range, new AbortController().signal),
      (error: unknown) =>
        error instanceof ApiError &&
        (error as { code?: string }).code === "report_scope_mismatch",
    );
  });

  it("audit report emits a count-only summary, never raw history", async () => {
    stubFetch(() =>
      envelope(
        page([
          {
            id: "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee",
            created_at: "2026-01-10T00:00:00Z",
            audit_ref: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
            event_id: EVENT_ID,
          },
        ]),
      ),
    );
    const report = await loadReport(
      "audit",
      ORG,
      range,
      new AbortController().signal,
    );
    assert.deepEqual(report.columns, ["Measure", "Count"]);
    assert.equal(report.rows[0][1], 1);
    assert.match(report.limitations[0], /only a count/i);
  });

  it("infrastructure report marks non-gateway services unavailable", async () => {
    stubFetch(() => envelope({ status: "ready" }));
    const report = await loadReport(
      "infrastructure",
      ORG,
      range,
      new AbortController().signal,
    );
    const rows = Object.fromEntries(
      report.rows.map((r) => [String(r[0]), r[1]]),
    );
    assert.equal(rows["Backend API"], "Ready");
    assert.equal(rows["Other infrastructure services"], "Unavailable");
  });

  it("archive-only report ids have no live source", async () => {
    await assert.rejects(
      loadReport("twin", ORG, range, new AbortController().signal),
      /no published live source/,
    );
  });
});

describe("development mock adapter", () => {
  const OLD_ENV = { ...process.env };

  afterEach(() => {
    process.env = { ...OLD_ENV };
  });

  it("is disabled outside development+mock env", () => {
    Object.assign(process.env, { NODE_ENV: "production" });
    process.env.NEXT_PUBLIC_ENABLE_API_MOCKS = "true";
    assert.throws(
      () => createDevelopmentMockApiClient(),
      (error: unknown) =>
        error instanceof ApiError &&
        (error as { code?: string }).code === "development_mocks_disabled",
    );
  });

  it("requires the explicit mock flag even in development", () => {
    Object.assign(process.env, { NODE_ENV: "development" });
    delete process.env.NEXT_PUBLIC_ENABLE_API_MOCKS;
    assert.throws(() => createDevelopmentMockApiClient());
  });

  it("serves only empty labelled collections when enabled", async () => {
    Object.assign(process.env, { NODE_ENV: "development" });
    process.env.NEXT_PUBLIC_ENABLE_API_MOCKS = "true";
    const client = createDevelopmentMockApiClient();
    const result = await client.get("/agents", AgentPageSchema);
    assert.equal(result.source, "development-mock");
    assert.deepEqual(result.data.items, []);
    assert.equal(result.data.has_more, false);
  });

  it("refuses non-collection and non-GET operations", async () => {
    Object.assign(process.env, { NODE_ENV: "development" });
    process.env.NEXT_PUBLIC_ENABLE_API_MOCKS = "true";
    const client = createDevelopmentMockApiClient();
    await assert.rejects(
      client.get("/admin/secret", AgentPageSchema),
      (error: unknown) => error instanceof ApiError && error.kind === "http",
    );
  });
});
