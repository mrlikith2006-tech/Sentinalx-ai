import assert from "node:assert/strict";
import test, { type TestContext } from "node:test";
import { z } from "zod";
import { ApiClient, buildApiUrl, type ApiTransport } from "@/lib/api/client";
import { ApiError } from "@/lib/api/api-error";
import { validateApiBaseUrl } from "@/lib/api/config";
import {
  AnalysisRequestSchema,
  DashboardFrameSchema,
  EventPageSchema,
  StatusSchema,
} from "@/lib/api/schemas";
import { gatewayQueryKeys } from "@/lib/api/query-keys";
import {
  GatewayEventsClient,
  isSameOriginSocket,
  SameOriginCookieProxyAdapter,
} from "@/services/gateway-websocket";
import {
  assessmentsByRiskCategory,
  countByDay,
  countedKinds,
  isValidDateRange,
  isWithinDateRange,
  latestEventsByProducer,
  pageCount,
  startDateToSince,
  type DashboardEvent,
} from "@/components/dashboard/metrics";

const origin = "https://fixture.example.invalid";
const reference = "00000000-0000-4000-8000-000000000100";
const date = "2026-12-11T00:00:00Z";
const makeClient = (transport: ApiTransport) =>
  new ApiClient({ transport, origin: () => origin, now: () => new Date(date) });
const envelope = (data: unknown) => ({ data, request_id: reference });

test("Gateway URLs preserve the same-origin prefix and accept only supported filters", () => {
  assert.equal(
    buildApiUrl(
      "/api/v1",
      "/events",
      { limit: 15, offset: 2, sort: "-created_at", since: date },
      origin,
    ).pathname,
    "/api/v1/events",
  );
  assert.equal(
    buildApiUrl(
      "/api/v1/",
      "events",
      { id: reference },
      origin,
    ).searchParams.get("id"),
    reference,
  );
  assert.throws(
    () => buildApiUrl("/api/v1", "../fixture", undefined, origin),
    /prefix/,
  );
  assert.throws(
    () => buildApiUrl("/api/v1", "events", { limit: 101 }, origin),
    { code: "invalid_query" },
  );
  for (const base of ["//other.invalid", "https://other.invalid", "/api\\bad"])
    assert.throws(() => validateApiBaseUrl(base, origin));
  assert.equal(
    validateApiBaseUrl("/api/v1/?stripped=true#fragment", origin).href,
    origin + "/api/v1/",
  );
  assert.notDeepEqual(
    gatewayQueryKeys.collection("events", "one"),
    gatewayQueryKeys.collection("events", "two"),
  );
  assert.deepEqual(
    gatewayQueryKeys.detail("events", "one", reference).slice(0, 2),
    gatewayQueryKeys.service("events"),
  );
});

test("Gateway schemas validate the payload, project success metadata and reject malformed responses", async () => {
  let calls = 0;
  const client = makeClient(async (target, options) => {
    calls++;
    assert.equal(String(target), origin + "/api/v1/analysis");
    assert.equal(
      new Headers(options?.headers).get("content-type"),
      "application/json",
    );
    assert.equal(new Headers(options?.headers).get("x-request-id")?.length, 36);
    assert.deepEqual(JSON.parse(String(options?.body)), {
      evidence_ref: reference,
    });
    return Response.json(envelope({ status: "ready" }));
  });
  await assert.rejects(
    client.post(
      "analysis",
      { evidence_ref: "bad" },
      AnalysisRequestSchema,
      StatusSchema,
    ),
    { code: "invalid_request_body" },
  );
  await assert.rejects(client.get("../outside", StatusSchema), {
    code: "invalid_api_configuration",
  });
  assert.equal(calls, 0);
  assert.deepEqual(
    await client.post(
      "analysis",
      { evidence_ref: reference },
      AnalysisRequestSchema,
      StatusSchema,
    ),
    {
      data: { status: "ready" },
      requestId: reference,
      receivedAt: new Date(date).toISOString(),
      source: "live",
    },
  );
  await assert.rejects(
    makeClient(async () => new Response("plain")).get(
      "events",
      EventPageSchema,
    ),
    { code: "invalid_json" },
  );
  await assert.rejects(
    makeClient(async () => Response.json(envelope({ items: [] }))).get(
      "events",
      EventPageSchema,
    ),
    { code: "response_schema_mismatch" },
  );
  const circular: { self?: unknown } = {};
  circular.self = circular;
  await assert.rejects(
    client.post("analysis", circular, z.unknown(), StatusSchema),
    { code: "request_not_serializable" },
  );
});

test("Gateway errors suppress raw metadata and only transient reads are retryable", async () => {
  const serviceUnavailable = makeClient(async () =>
    Response.json(
      {
        error: {
          code: "dependency_unavailable",
          request_id: reference,
          message: "untrusted fixture detail",
          retryable: true,
        },
      },
      { status: 503 },
    ),
  );
  await assert.rejects(
    serviceUnavailable.get("health", StatusSchema),
    (error: ApiError) => {
      assert.equal(error.code, "dependency_unavailable");
      assert.equal(error.requestId, reference);
      assert.equal(error.retryable, true);
      assert.equal(
        error.userMessage,
        "The service is temporarily unavailable.",
      );
      assert.ok(!error.message.includes("fixture detail"));
      return true;
    },
  );
  await assert.rejects(
    serviceUnavailable.post("health", {}, z.object({}), StatusSchema),
    { retryable: false },
  );
  for (const [status, message] of [
    [401, "Your session is no longer valid. Sign in again."],
    [403, "The server denied access to this resource."],
    [501, "This service operation is not implemented yet."],
  ] as const) {
    await assert.rejects(
      makeClient(
        async () =>
          new Response("fixture", {
            status,
            headers: { "x-request-id": reference },
          }),
      ).get("events", EventPageSchema),
      (error: ApiError) =>
        error.requestId === reference &&
        error.userMessage === message &&
        !error.retryable,
    );
  }
  await assert.rejects(
    makeClient(async () => {
      throw new Error("offline");
    }).get("events", EventPageSchema),
    { kind: "network", retryable: true },
  );
});

test("Gateway requests distinguish cancellation from timeouts even during body reads", async () => {
  const pending = makeClient(
    async (_input, options) =>
      new Promise((_resolve, reject) => {
        options?.signal?.addEventListener(
          "abort",
          () => reject(options.signal?.reason),
          { once: true },
        );
      }),
  );
  const aborted = new AbortController();
  aborted.abort();
  await assert.rejects(
    pending.get("events", EventPageSchema, { signal: aborted.signal }),
    { kind: "cancelled" },
  );
  const cancellation = new AbortController();
  const request = pending.get("events", EventPageSchema, {
    signal: cancellation.signal,
  });
  cancellation.abort();
  await assert.rejects(request, { kind: "cancelled" });
  await assert.rejects(
    pending.get("events", EventPageSchema, { timeoutMs: 5 }),
    { kind: "timeout", retryable: true },
  );
  const bodyClient = makeClient(
    async (_input, options) =>
      new Response(
        new ReadableStream({
          start(stream) {
            options?.signal?.addEventListener(
              "abort",
              () => stream.error(options.signal?.reason),
              { once: true },
            );
          },
        }),
      ),
  );
  await assert.rejects(
    bodyClient.get("events", EventPageSchema, { timeoutMs: 5 }),
    { kind: "timeout" },
  );
});

class FixtureSocket {
  static sockets: FixtureSocket[] = [];
  onmessage?: (event: { data: unknown }) => void;
  onclose?: (event: { code: number }) => void;
  closeCode?: number;
  constructor(readonly url: URL) {
    FixtureSocket.sockets.push(this);
  }
  message(data: unknown) {
    this.onmessage?.({ data });
  }
  close(code: number) {
    if (code !== 1000 && !(code >= 3000 && code <= 4999))
      throw new DOMException(
        "Unsupported client close code",
        "InvalidAccessError",
      );
    this.closeCode = code;
    this.remoteClose(code);
  }
  remoteClose(code: number) {
    this.onclose?.({ code });
  }
}

function useFixtureSockets(t: TestContext) {
  const descriptor = Object.getOwnPropertyDescriptor(globalThis, "WebSocket")!;
  Object.defineProperty(globalThis, "WebSocket", {
    configurable: true,
    value: FixtureSocket,
  });
  t.after(() => Object.defineProperty(globalThis, "WebSocket", descriptor));
  FixtureSocket.sockets.length = 0;
}

test("WebSocket frame order, malformed frame handling and terminal close are browser compatible", async (t) => {
  useFixtureSockets(t);
  const adapter = new SameOriginCookieProxyAdapter("/events/ws");
  assert.equal(
    (await adapter.connectionUrl()).href,
    "ws://localhost/events/ws",
  );
  assert.equal(
    isSameOriginSocket(
      new URL("wss://fixture.example.invalid/events/ws"),
      origin,
    ),
    true,
  );
  assert.equal(
    isSameOriginSocket(new URL("wss://other.invalid/events/ws"), origin),
    false,
  );
  await assert.rejects(
    new SameOriginCookieProxyAdapter(
      "/events/ws?unexpected=yes",
    ).connectionUrl(),
  );
  await assert.rejects(new SameOriginCookieProxyAdapter().connectionUrl());

  const client = new GatewayEventsClient(adapter);
  const frames: string[] = [];
  const states: string[] = [];
  const stopFrames = client.subscribe((frame) => frames.push(frame.type));
  const stopStates = client.subscribeState((state) => states.push(state));
  await Promise.all([client.connect(), client.connect()]);
  const socket = FixtureSocket.sockets.at(-1)!;
  assert.deepEqual(states, ["idle", "connecting"]);
  socket.message(JSON.stringify({ type: "dashboard.connected", version: 1 }));
  assert.deepEqual(frames, ["dashboard.connected"]);
  stopFrames();
  socket.message("{");
  assert.equal(socket.closeCode, 4002);
  assert.equal(client.getState(), "unavailable");
  stopStates();
  client.disconnect();
  assert.equal(client.getState(), "closed");
  assert.equal(
    DashboardFrameSchema.safeParse({ type: "dashboard.connected", version: 2 })
      .success,
    false,
  );
});

test("WebSocket reconnects after a transient close and stops on denial", async (t) => {
  useFixtureSockets(t);
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const client = new GatewayEventsClient(
    new SameOriginCookieProxyAdapter("/events/ws"),
    1,
  );
  await client.connect();
  const first = FixtureSocket.sockets.at(-1)!;
  first.remoteClose(1006);
  assert.equal(client.getState(), "reconnecting");
  t.mock.timers.tick(500);
  await Promise.resolve();
  const retried = FixtureSocket.sockets.at(-1)!;
  assert.notEqual(first, retried);
  retried.remoteClose(4403);
  assert.equal(client.getState(), "denied");
  client.disconnect();
  t.mock.timers.tick(10000);
  assert.equal(FixtureSocket.sockets.at(-1), retried);
});

test("Dashboard chart counts group real UTC dates and keep absent and partial totals distinct", () => {
  const range = { startDate: "2026-12-11", endDate: "2026-12-11" };
  const rows = [
    "2026-12-10T23:30:00-02:00",
    date,
    "2026-12-11T00:30:00+02:00",
    "invalid",
  ];
  assert.deepEqual(
    countByDay(rows, (value) => value, range),
    [{ label: "2026-12-11", value: 2 }],
  );
  assert.equal(startDateToSince(""), undefined);
  assert.equal(startDateToSince("bad"), undefined);
  assert.equal(startDateToSince(range.startDate), "2026-12-11T00:00:00.000Z");
  assert.equal(isValidDateRange({ ...range, endDate: "2026-12-10" }), false);
  assert.equal(isWithinDateRange(undefined, range), false);
  assert.equal(
    isWithinDateRange(undefined, { startDate: "", endDate: "" }),
    true,
  );
  assert.equal(pageCount(undefined), null);
  assert.equal(
    pageCount({ items: [1], offset: 0, limit: 1, has_more: false })?.value,
    "1",
  );
  const partial = { items: [1, 2], offset: 0, limit: 2, has_more: true };
  assert.equal(pageCount(partial)?.value, "2+");
  assert.equal(pageCount(partial, 1)?.value, "≥1");
  assert.equal(pageCount(partial, 0)?.value, "Partial");
  assert.deepEqual(
    assessmentsByRiskCategory([]).map((row) => row.value),
    [0, 0, 0, 0, 0],
  );
  const base = {
    organization_id: reference,
    subject_ref: reference,
    correlation_id: reference,
    producer: "gateway",
  } as const;
  const events: DashboardEvent[] = [
    { ...base, kind: "service.healthy", occurred_at: rows[2] },
    { ...base, kind: "security.assessed" },
    { ...base, kind: "service.failed", occurred_at: rows[0] },
  ];
  assert.equal(latestEventsByProducer(events)[0]?.[1].kind, "service.failed");
  assert.equal(countedKinds(events, ["security.assessed"]), 1);
});
