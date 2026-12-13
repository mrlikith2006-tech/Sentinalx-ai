/**
 * Phase 7 browser E2E fixtures — deterministic route mocks.
 *
 * Everything here is synthetic: fixture UUIDs, `example.invalid` identities
 * and in-page route interception. No real backend, credentials or network
 * egress is involved. `installMocks` is only used in `--mode=mock`; the
 * Phase 8 live mode never installs these handlers.
 */

export const ORG_A = "00000000-0000-4000-8000-000000000001";
export const ORG_B = "00000000-0000-4000-8000-000000000002";
export const REQUEST_ID = "00000000-0000-4000-8000-000000000033";
export const SIMULATION_ID = "00000000-0000-4000-8000-000000000005";
export const APPROVAL_ID = "00000000-0000-4000-8000-000000000006";
export const AGENT_ONE = "00000000-0000-4000-8000-000000000011";
export const AGENT_TWO = "00000000-0000-4000-8000-000000000022";

const id = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
const occurred = new Date(Date.now() - 60_000).toISOString();

export function createMockState() {
  return {
    authenticated: true,
    sessionExpired: false,
    activeOrg: ORG_A,
    logoutCalled: false,
    loginCalled: false,
    orgSwitches: [],
    failPaths: new Set(),
    denyPosts: false,
    eventReads: 0,
    deniedMutations: 0,
    twinState: "pending",
    twinActions: [],
    agentIds: [AGENT_ONE, AGENT_TWO],
  };
}

function session(state) {
  return {
    session_id: "synthetic-e2e-session",
    authenticated_at: occurred,
    expires_at: new Date(Date.now() + 300_000).toISOString(),
    user: {
      subject_id: "synthetic-e2e-user",
      display_name: "Fixture operator",
      email: "masked@example.invalid",
    },
    organizations: [
      { organization_id: ORG_A, display_name: "Fixture tenant A" },
      { organization_id: ORG_B, display_name: "Fixture tenant B" },
    ],
    active_organization_id: state.activeOrg,
    roles: [],
    permissions: [],
  };
}

const event = (n, org = ORG_A) => ({
  schema_version: "1.0",
  event_id: id(900 + n),
  correlation_id: id(800 + n),
  organization_id: org,
  subject_ref: id(3),
  occurred_at: occurred,
  kind: "security.assessed",
  producer: "gateway",
});

const pageData = (items) => ({
  items,
  has_more: false,
  limit: 20,
  offset: 0,
});

const envelope = (data) => ({ data, request_id: REQUEST_ID });

const agentItem = (uuid) => ({
  id: uuid,
  created_at: occurred,
  agent_ref: uuid,
});

const collections = {
  "/api/v1/agents": (state) => pageData(state.agentIds.map(agentItem)),
  "/api/v1/sessions": () => pageData([]),
  "/api/v1/security/assessments": () => pageData([]),
  "/api/v1/risk/assessments": () => pageData([]),
  "/api/v1/events": (state) => {
    state.eventReads += 1;
    return pageData([event(10, state.activeOrg), event(11, state.activeOrg)]);
  },
  "/api/v1/approvals": () =>
    pageData([
      {
        id: id(7),
        created_at: occurred,
        approval_ref: APPROVAL_ID,
        event_id: id(910),
      },
    ]),
  "/api/v1/policies": () =>
    pageData([
      {
        id: id(21),
        created_at: occurred,
        policy_ref: id(22),
        version: "1.0.0",
      },
    ]),
  "/api/v1/audit": () =>
    pageData([
      {
        id: id(31),
        created_at: occurred,
        audit_ref: id(32),
        event_id: id(910),
      },
    ]),
  "/api/v1/models": () => pageData([]),
  "/api/v1/experiments": () => pageData([]),
  "/api/v1/benchmarks": () => pageData([]),
};

function riskAssessment() {
  return {
    assessment_id: id(41),
    context: {
      organization_id: ORG_A,
      agent_ref: id(3),
      request_id: REQUEST_ID,
      decision_id: id(42),
    },
    assessed_at: occurred,
    config: {},
    review_ref: null,
    signals: {},
    explanation: {
      score: null,
      category: "UNKNOWN",
      coverage: 0,
      factors: [],
    },
  };
}

function twinRun(state) {
  return {
    simulation_id: SIMULATION_ID,
    organization_id: state.activeOrg,
    name: "Fixture verification run",
    state: state.twinState,
    scenario_id: null,
    created_at: occurred,
    clock_seconds: 0,
    event_count: 0,
  };
}

/**
 * Install deterministic route mocks on a Playwright page.
 * Returns the mutable mock state so tests can flip failure modes.
 */
export async function installMocks(page, state = createMockState()) {
  await page.route("**/auth/session", (route) => {
    if (!state.authenticated)
      return route.fulfill({
        status: 401,
        json: { error: { code: "unauthenticated" } },
      });
    if (state.sessionExpired)
      return route.fulfill({
        status: 401,
        json: { error: { code: "session_expired" } },
      });
    return route.fulfill({ json: session(state) });
  });
  await page.route("**/auth/login", (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    state.loginCalled = true;
    state.authenticated = true;
    return route.fulfill({ json: { redirect_url: "/dashboard" } });
  });
  await page.route("**/auth/logout", (route) => {
    state.logoutCalled = true;
    state.authenticated = false;
    return route.fulfill({ status: 204 });
  });
  await page.route("**/auth/organization", (route) => {
    const body = route.request().postDataJSON?.() ?? {};
    state.orgSwitches.push(body.organization_id);
    if (body.organization_id === ORG_B) {
      state.activeOrg = ORG_B;
      state.agentIds = [id(201), id(202)];
    } else {
      state.activeOrg = ORG_A;
      state.agentIds = [AGENT_ONE, AGENT_TWO];
    }
    return route.fulfill({ json: session(state) });
  });

  await page.route("**/api/v1/**", (route) => {
    const url = new URL(route.request().url());
    const pathname = url.pathname;
    if (state.failPaths.has(pathname))
      return route.fulfill({
        status: 503,
        json: { error: { code: "unavailable" } },
      });

    if (route.request().method() !== "GET") {
      if (state.denyPosts) {
        state.deniedMutations += 1;
        return route.fulfill({
          status: 403,
          json: { error: { code: "forbidden" } },
        });
      }
      if (pathname === "/api/v1/risk/assessments")
        return route.fulfill({ json: envelope(riskAssessment()) });
      if (pathname === "/api/v1/inference")
        return route.fulfill({
          json: envelope({
            decision_id: id(43),
            outcome: "allow",
            output: null,
            usage: null,
            latency_ms: null,
            approval_ref: null,
          }),
        });
      return route.fulfill({
        json: envelope({ operation_id: id(50), status: "accepted" }),
      });
    }

    if (pathname === "/api/v1/dashboard")
      return route.fulfill({
        json: envelope({
          organization_id: state.activeOrg,
          events_path: "/api/v1/events",
          live_events_path: "/api/v1/events/ws",
        }),
      });
    if (pathname === "/api/v1/settings")
      return route.fulfill({ json: envelope({ requests_per_minute: 60 }) });
    if (
      pathname === "/api/v1/health/live" ||
      pathname === "/api/v1/health/ready"
    )
      return route.fulfill({ json: envelope({ status: "ok" }) });

    const collection = collections[pathname];
    if (collection) return route.fulfill({ json: envelope(collection(state)) });
    if (pathname.startsWith("/api/v1/risk/assessments/"))
      return route.fulfill({
        status: 404,
        json: { error: { code: "not_found" } },
      });
    return route.fulfill({
      status: 404,
      json: { error: { code: "not_found" } },
    });
  });

  await page.route("**/twin/v1/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    const prefix = `/twin/v1/simulations/${SIMULATION_ID}`;
    if (path === "/twin/v1/simulations")
      return route.fulfill({
        json: { ...pageData([twinRun(state)]), total: 1 },
      });
    if (path === prefix) return route.fulfill({ json: twinRun(state) });
    const next = {
      start: "running",
      pause: "paused",
      resume: "running",
      cancel: "cancelled",
    };
    const action = path.slice(prefix.length + 1);
    if (path.startsWith(prefix + "/") && Object.hasOwn(next, action)) {
      if (route.request().method() !== "POST")
        return route.fulfill({ status: 405, json: {} });
      state.twinActions.push(action);
      state.twinState = next[action];
      return route.fulfill({ json: twinRun(state) });
    }
    if (path === prefix + "/result")
      return route.fulfill({
        json: {
          simulation_id: SIMULATION_ID,
          state: state.twinState,
          completed_at: null,
          report: {},
        },
      });
    if (path === "/twin/v1/resources")
      return route.fulfill({
        json: {
          organization_id: state.activeOrg,
          active_simulations: 1,
          queued_jobs: 0,
          events_processed: 0,
          resource_limits: {},
          utilization: {},
        },
      });
    return route.fulfill({ json: { ...pageData([]), total: 0 } });
  });

  await page.routeWebSocket("**/events/ws", (route) => {
    state.wsRoute = route;
    route.send(JSON.stringify({ type: "dashboard.connected", version: 1 }));
  });

  return state;
}
