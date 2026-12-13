import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { chromium, firefox, webkit } from "playwright-core";

const origin = process.env.SENTINEL_VERIFY_URL ?? "http://127.0.0.1:3118";
assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/);
const engine = process.env.SENTINEL_BROWSER ?? "chrome";
assert.ok(
  ["chrome", "msedge", "chromium", "firefox", "webkit"].includes(engine),
);
const smoke = process.argv.includes("--smoke");
const browser =
  engine === "firefox"
    ? await firefox.launch()
    : engine === "webkit"
      ? await webkit.launch()
      : engine === "chromium"
        ? await chromium.launch()
        : await chromium.launch({ channel: engine });
const page = await browser.newPage({
  baseURL: origin,
  viewport: { width: 1366, height: 768 },
  acceptDownloads: true,
});
page.setDefaultTimeout(12_000);
const id = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
const organization = id(1);
const simulation = id(5);
const approval = id(6);
const requestId = id(9);
const occurred = new Date(Date.now() - 60_000).toISOString();
const event = (n) => ({
  schema_version: "1.0",
  event_id: id(n),
  correlation_id: id(800 + n),
  organization_id: organization,
  subject_ref: id(3),
  occurred_at: occurred,
  kind: "security.assessed",
  producer: "gateway",
});
const collection = (items) => ({
  items,
  has_more: false,
  limit: 20,
  offset: 0,
});
const gateway = (data) => ({ data, request_id: requestId });
const errors = [];
const checks = [];
let eventReads = 0;
let deniedMutations = 0;
let failEvents = false;
let socket;
let sockets = 0;
let state = "pending";
const actions = [];
const run = () => ({
  simulation_id: simulation,
  organization_id: organization,
  name: "Fictional verification run",
  state,
  scenario_id: null,
  created_at: occurred,
  clock_seconds: 0,
  event_count: 0,
});
page.on("pageerror", (error) => errors.push(error.message));

try {
  await page.route("**/auth/session", (route) =>
    route.fulfill({
      json: {
        session_id: "synthetic-verification-session",
        authenticated_at: occurred,
        expires_at: new Date(Date.now() + 300_000).toISOString(),
        user: {
          subject_id: "synthetic-verifier",
          display_name: "Fixture verifier",
          email: "masked@example.invalid",
        },
        organizations: [
          { organization_id: organization, display_name: "Synthetic tenant" },
        ],
        active_organization_id: organization,
        roles: [],
        permissions: [],
      },
    }),
  );
  await page.route("**/api/v1/**", (route) => {
    const url = new URL(route.request().url());
    if (route.request().method() !== "GET") {
      deniedMutations++;
      return route.fulfill({ status: 403, json: {} });
    }
    if (url.pathname === "/api/v1/events") {
      eventReads++;
      if (failEvents) return route.fulfill({ status: 503, json: {} });
      return route.fulfill({
        json: gateway(
          collection(
            url.searchParams.has("id") ? [event(10)] : [event(10), event(11)],
          ),
        ),
      });
    }
    if (url.pathname === "/api/v1/approvals")
      return route.fulfill({
        json: gateway(
          collection([
            {
              id: id(7),
              created_at: occurred,
              approval_ref: approval,
              event_id: id(10),
            },
          ]),
        ),
      });
    if (url.pathname === "/api/v1/agents")
      return route.fulfill({ json: gateway(collection([])) });
    return route.fulfill({ status: 501, json: {} });
  });
  await page.route("**/twin/v1/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    const prefix = `/twin/v1/simulations/${simulation}`;
    if (path === "/twin/v1/simulations")
      return route.fulfill({ json: { ...collection([run()]), total: 1 } });
    if (path === prefix) return route.fulfill({ json: run() });
    const next = {
      start: "running",
      pause: "paused",
      resume: "running",
      cancel: "cancelled",
    };
    const action = path.slice(prefix.length + 1);
    if (path.startsWith(prefix + "/") && Object.hasOwn(next, action)) {
      assert.equal(route.request().method(), "POST");
      actions.push(action);
      state = next[action];
      return route.fulfill({ json: run() });
    }
    if (path === prefix + "/result")
      return route.fulfill({
        json: {
          simulation_id: simulation,
          state,
          completed_at: null,
          report: {},
        },
      });
    if (path === "/twin/v1/resources")
      return route.fulfill({
        json: {
          organization_id: organization,
          active_simulations: 1,
          queued_jobs: 0,
          events_processed: 0,
          resource_limits: {},
          utilization: {},
        },
      });
    return route.fulfill({ json: { ...collection([]), total: 0 } });
  });
  if (!smoke)
    await page.routeWebSocket("**/events/ws", (route) => {
      socket = route;
      sockets++;
      route.send(JSON.stringify({ type: "dashboard.connected", version: 1 }));
    });

  if (!smoke) {
    await page.goto("/dashboard");
    await page.locator(".security-dashboard h1").waitFor();
    await page.getByText("Unavailable", { exact: true }).first().waitFor();
    checks.push("dashboard unavailable states");
  }
  await page.goto("/threat-monitoring");
  await page
    .getByRole("heading", { name: "Threat monitoring", level: 1 })
    .waitFor();
  const table = page.getByRole("table", {
    name: "Security events with severity, producer and correlation identifiers",
  });
  await table.locator("tbody tr").nth(1).waitFor();
  assert.equal(await table.locator("tbody tr").count(), 2);
  await page.locator(".tm-chart-grid summary").first().click();
  const chartData = page.getByRole("table", { name: "Security events by day" });
  assert.equal(
    (
      await chartData
        .locator("tbody tr")
        .first()
        .locator("td")
        .last()
        .innerText()
    ).trim(),
    "2",
  );
  await table.getByRole("button", { name: "Inspect" }).first().click();
  await page.getByRole("dialog", { name: "Security event details" }).waitFor();
  await page.keyboard.press("Escape");
  checks.push("threat table, chart count, and detail dialog");

  if (!smoke) {
    await page.getByText("Live feed connected", { exact: true }).waitFor();
    socket.send(
      JSON.stringify({
        type: "dashboard.event",
        version: 1,
        category: "security",
        severity: "warning",
        event: event(12),
      }),
    );
    await page.getByRole("button", { name: "Notifications, 1 unread" }).click();
    await page
      .getByRole("dialog", { name: "Notifications" })
      .getByText("Security assessment recorded")
      .waitFor();
    await page.getByRole("button", { name: "Mark read", exact: true }).click();
    await page.getByText("0 unread · current session").waitFor();
    await page.keyboard.press("Escape");
    socket.close({ code: 1012, reason: "synthetic restart" });
    await page.getByText("Reconnecting", { exact: true }).waitFor();
    await page.getByText("Live feed connected", { exact: true }).waitFor();
    assert.ok(sockets >= 2, "WebSocket should reconnect");
    checks.push("WebSocket reconnect and notification read");
    socket.send("synthetic non-JSON frame");
    await page.getByText("Live feed unavailable", { exact: true }).waitFor();
    checks.push("malformed frame fails closed in the browser");
  }

  const search = page.getByRole("button", { name: "Search SentinelAI X" });
  await search.click();
  const dialog = page.getByRole("dialog", { name: "Search SentinelAI X" });
  await dialog
    .getByRole("combobox", { name: "Search workspace" })
    .fill("Graph intelligence");
  await dialog
    .getByRole("group", { name: "Navigation" })
    .getByRole("option", { name: /Graph Intelligence/i })
    .click();
  await page.waitForURL("**/graph-intelligence");
  await page.locator(".gi-canvas canvas").first().waitFor();
  const nodeFilter = page.getByRole("textbox", { name: "Search nodes" });
  await nodeFilter.fill("no fixture node matches this");
  await page.getByText("No graph elements match these filters").waitFor();
  await nodeFilter.clear();
  await page.locator(".gi-canvas canvas").first().waitFor();
  checks.push("global search, graph rendering, and graph filtering");

  if (!smoke) {
    await page.goto("/zero-trust");
    await page
      .getByRole("table", { name: "Approval and event reference metadata" })
      .getByText(approval)
      .waitFor();
    await page
      .getByText("Approval and rejection unavailable", { exact: true })
      .waitFor();
    assert.equal(
      await page.getByRole("button", { name: /^(approve|reject)$/i }).count(),
      0,
    );
    checks.push("read-only human approval interface");

    await page.goto("/digital-twin");
    await page.getByLabel("Select a simulation").selectOption(simulation);
    const start = page.getByRole("button", { name: "Start", exact: true });
    const pause = page.getByRole("button", { name: "Pause", exact: true });
    const resume = page.getByRole("button", { name: "Resume", exact: true });
    const cancel = page.getByRole("button", {
      name: "Cancel simulation",
      exact: true,
    });
    await start.waitFor();
    assert.equal(await pause.isEnabled(), false);
    await start.click();
    await pause.click();
    await resume.click();
    await cancel.click();
    let confirmation = page.getByRole("alertdialog", {
      name: "Cancel this simulation?",
    });
    await confirmation.getByRole("button", { name: "Keep simulation" }).click();
    assert.deepEqual(actions, ["start", "pause", "resume"]);
    await cancel.click();
    confirmation = page.getByRole("alertdialog", {
      name: "Cancel this simulation?",
    });
    await confirmation
      .getByRole("button", { name: "Cancel simulation" })
      .click();
    await page.getByText("CANCELLED", { exact: true }).first().waitFor();
    assert.deepEqual(actions, ["start", "pause", "resume", "cancel"]);
    checks.push("Twin simulation transitions and cancellation confirmation");

    await page.goto("/reports?template=research");
    await page.getByRole("button", { name: "Generate preview" }).click();
    const download = page.waitForEvent("download");
    await page.getByRole("button", { name: "Download JSON" }).click();
    const artifact = await download;
    assert.match(
      artifact.suggestedFilename(),
      /^sentinelai-research-.*\.json$/,
    );
    const exported = JSON.parse(await readFile(await artifact.path(), "utf8"));
    assert.equal(exported.schemaVersion, "1.0.0");
    assert.ok(exported.rows.length > 0);
    checks.push("archive report preview and JSON export");

    failEvents = true;
    const before = eventReads;
    await page.goto("/threat-monitoring");
    await page
      .getByText("Event history unavailable", { exact: true })
      .waitFor();
    assert.ok(eventReads > before);
    failEvents = false;
    await page.getByRole("button", { name: "Try again" }).first().click();
    await table.locator("tbody tr").nth(1).waitFor();
    checks.push("unavailable Gateway response and retry recovery");

    await page.goto("/reports");
    await page.getByLabel("Experiment reference UUID").fill(requestId);
    await page.getByLabel("Evidence reference UUID").fill(requestId);
    await page.getByRole("button", { name: "Submit report request" }).click();
    await page
      .getByText("The server denied access to this resource.", { exact: true })
      .waitFor();
    assert.equal(deniedMutations, 1);
    assert.equal(
      await page
        .getByText(/The contract does not return a completed report/)
        .count(),
      0,
    );
    checks.push(
      "denied report mutation shows scoped error without a success receipt",
    );
  }
  assert.deepEqual(errors, []);
  console.log(JSON.stringify({ engine, version: browser.version(), checks }));
} catch (error) {
  console.error({ engine, page: new URL(page.url()).pathname, checks, errors });
  throw error;
} finally {
  await browser.close();
}
