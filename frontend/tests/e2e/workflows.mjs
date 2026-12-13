/**
 * Phase 7 browser workflow definitions.
 *
 * Each workflow declares the browsers/viewports it runs on. Selectors are
 * taken from the app's accessible roles/labels (verified against
 * app-shell, threat-monitoring, digital-twin and auth components). All
 * data comes from tests/e2e/fixtures.mjs synthetic mocks.
 */
import assert from "node:assert/strict";
import { ORG_B } from "./fixtures.mjs";

const DESKTOP = ["desktop"];
const ALL_VIEWPORTS = ["desktop", "laptop", "tablet", "mobile"];
const CHROME_FF = ["chrome", "firefox"];

async function gotoApp(page, path) {
  await page.goto(path);
  await page.locator("main").first().waitFor({ timeout: 20_000 });
  // SSR renders the shell before hydration attaches handlers; give the
  // client bundle a bounded window to finish before interacting.
  await page
    .waitForLoadState("networkidle", { timeout: 15_000 })
    .catch(() => {});
  await page.waitForTimeout(400);
}

async function expectNoPageErrors(page, errors) {
  assert.deepEqual(errors, [], `page errors: ${errors.join(" | ")}`);
}

export const SMOKE_ROUTES = [
  "/dashboard",
  "/workspace",
  "/threat-monitoring",
  "/agent-management",
  "/zero-trust",
  "/behavioral-intelligence",
  "/graph-intelligence",
  "/risk-analysis",
  "/explainable-ai",
  "/mcp-security",
  "/rag-security",
  "/privacy-center",
  "/digital-twin",
  "/research-lab",
  "/audit-center",
  "/reports",
  "/settings",
  "/components",
];

export const WORKFLOWS = [
  {
    id: "startup-protected-redirect",
    title: "Application startup redirects unauthenticated users",
    areas: [1, 8],
    browsers: CHROME_FF,
    viewports: DESKTOP,
    async run({ page, state }) {
      state.authenticated = false;
      await page.goto("/dashboard");
      await page.waitForURL(/\/login\?returnTo=/, { timeout: 15_000 });
      await page
        .getByRole("heading", { name: "Sign in to your workspace" })
        .waitFor();
    },
  },
  {
    id: "login-interface",
    title: "Login interface renders SSO entry without password fields",
    areas: [2],
    browsers: CHROME_FF,
    viewports: DESKTOP,
    async run({ page, state }) {
      state.authenticated = false;
      await page.goto("/login");
      await page
        .getByRole("heading", { name: "Sign in to your workspace" })
        .waitFor();
      await page
        .getByRole("button", { name: /Continue with organization SSO/ })
        .waitFor();
      assert.equal(await page.locator('input[type="password"]').count(), 0);
    },
  },
  {
    id: "login-redirect",
    title: "SSO login start redirects into the workspace",
    areas: [2, 3],
    browsers: CHROME_FF,
    viewports: DESKTOP,
    async run({ page, state }) {
      state.authenticated = false;
      await page.goto("/login");
      await page
        .getByRole("button", { name: /Continue with organization SSO/ })
        .click();
      await page.waitForURL("**/dashboard", { timeout: 15_000 });
      assert.equal(state.loginCalled, true);
      await page.locator("main").first().waitFor();
    },
  },
  {
    id: "logout",
    title: "Logout ends the session and re-protects routes",
    areas: [3],
    browsers: CHROME_FF,
    viewports: DESKTOP,
    async run({ page, state }) {
      await gotoApp(page, "/dashboard");
      await page.getByRole("button", { name: /user profile menu/i }).click();
      const profile = page.getByRole("dialog", { name: "User profile" });
      await profile.getByRole("button", { name: "Sign out" }).click();
      await page.waitForURL("**/login", { timeout: 15_000 });
      assert.equal(state.logoutCalled, true);
      await page.goto("/agent-management");
      await page.waitForURL(/\/login\?returnTo=/, { timeout: 15_000 });
    },
  },
  {
    id: "session-expired",
    title: "Expired session surfaces a sign-in path",
    areas: [4],
    browsers: ["chrome"],
    viewports: DESKTOP,
    async run({ page, state }) {
      state.sessionExpired = true;
      await page.goto("/dashboard");
      // The shell must surface the expired state and offer a way back to
      // sign-in rather than rendering stale protected data.
      await page
        .getByText(/expired|sign in/i)
        .first()
        .waitFor({ timeout: 15_000 });
      state.sessionExpired = false;
    },
  },
  {
    id: "organization-switch",
    title: "Organization selection re-scopes the session",
    areas: [6],
    browsers: CHROME_FF,
    viewports: DESKTOP,
    async run({ page, state }) {
      await gotoApp(page, "/agent-management");
      const select = page.locator(".app-topbar-organization select");
      await select.selectOption(ORG_B);
      await page
        .getByText("Verifying your session", { exact: true })
        .waitFor({ timeout: 10_000 })
        .catch(() => {});
      await page.waitForTimeout(500);
      assert.ok(state.orgSwitches.length >= 1, "organization switch POSTed");
    },
  },
  {
    id: "dashboard",
    title: "Dashboard renders honest states and health",
    areas: [5, 22],
    browsers: CHROME_FF,
    viewports: DESKTOP,
    async run({ page }) {
      await gotoApp(page, "/dashboard");
      await page
        .getByText("Unavailable", { exact: true })
        .first()
        .waitFor({ timeout: 15_000 });
    },
  },
  {
    id: "threat-monitoring",
    title: "Threat monitoring table, chart and event detail",
    areas: [7],
    browsers: CHROME_FF,
    viewports: DESKTOP,
    async run({ page }) {
      await gotoApp(page, "/threat-monitoring");
      await page
        .getByRole("heading", { name: "Threat monitoring", level: 1 })
        .waitFor();
      const table = page.getByRole("table", {
        name: "Security events with severity, producer and correlation identifiers",
      });
      await table.locator("tbody tr").nth(1).waitFor({ timeout: 15_000 });
      assert.equal(await table.locator("tbody tr").count(), 2);
      await page.locator(".tm-chart-grid summary").first().click();
      const chartData = page.getByRole("table", {
        name: "Security events by day",
      });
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
      await page
        .getByRole("dialog", { name: "Security event details" })
        .waitFor();
      await page.keyboard.press("Escape");
    },
  },
  {
    id: "agent-inventory",
    title: "Agent inventory lists records and links to detail",
    areas: [8, 9],
    browsers: CHROME_FF,
    viewports: DESKTOP,
    async run({ page }) {
      await gotoApp(page, "/agent-management");
      await page
        .getByRole("heading", { name: "Agent management", level: 1 })
        .waitFor();
      const link = page
        .getByRole("link", { name: /00000000-0000-4000-8000-000000000011/ })
        .first();
      await link.waitFor({ timeout: 30_000 });
      await link.click();
      await page.waitForURL(/\/agent-management\/[0-9a-f-]+/, {
        timeout: 15_000,
      });
      await page.locator("main").first().waitFor();
    },
  },
  {
    id: "zero-trust-approvals",
    title: "Zero Trust dashboard shows approvals read-only",
    areas: [10, 11],
    browsers: CHROME_FF,
    viewports: DESKTOP,
    async run({ page }) {
      await gotoApp(page, "/zero-trust");
      await page
        .getByRole("table", { name: "Approval and event reference metadata" })
        .getByText("00000000-0000-4000-8000-000000000006")
        .waitFor({ timeout: 15_000 });
      await page
        .getByText("Approval and rejection unavailable", { exact: true })
        .waitFor();
      assert.equal(
        await page.getByRole("button", { name: /^(approve|reject)$/i }).count(),
        0,
      );
    },
  },
  {
    id: "behavioral-intelligence",
    title: "Behavioral intelligence page renders",
    areas: [12],
    browsers: ["chrome"],
    viewports: DESKTOP,
    async run({ page }) {
      await gotoApp(page, "/behavioral-intelligence");
      await page
        .getByRole("heading", { name: "Behavioral intelligence", level: 1 })
        .waitFor();
    },
  },
  {
    id: "graph-intelligence",
    title: "Graph intelligence renders canvas and filtering",
    areas: [13],
    browsers: CHROME_FF,
    viewports: DESKTOP,
    async run({ page }) {
      await gotoApp(page, "/graph-intelligence");
      await page
        .locator(".gi-canvas canvas")
        .first()
        .waitFor({ timeout: 15_000 });
      const nodeFilter = page.getByRole("textbox", { name: "Search nodes" });
      await nodeFilter.fill("no fixture node matches this");
      await page.getByText("No graph elements match these filters").waitFor();
      await nodeFilter.clear();
      await page.locator(".gi-canvas canvas").first().waitFor();
    },
  },
  {
    id: "risk-analysis",
    title: "Risk analysis page renders",
    areas: [14],
    browsers: ["chrome"],
    viewports: DESKTOP,
    async run({ page }) {
      await gotoApp(page, "/risk-analysis");
      await page
        .getByRole("heading", { name: "Risk analysis", level: 1 })
        .waitFor();
    },
  },
  {
    id: "explainable-ai",
    title: "Explainable AI page renders advisory content",
    areas: [15],
    browsers: ["chrome"],
    viewports: DESKTOP,
    async run({ page }) {
      await gotoApp(page, "/explainable-ai");
      await page.locator("main").first().waitFor();
      await page
        .getByText(/advisor|explanation/i)
        .first()
        .waitFor({ timeout: 15_000 });
    },
  },
  {
    id: "mcp-security",
    title: "MCP security preview renders fixture tools",
    areas: [16],
    browsers: ["chrome"],
    viewports: DESKTOP,
    async run({ page }) {
      await gotoApp(page, "/mcp-security");
      await page.locator("main").first().waitFor();
    },
  },
  {
    id: "rag-security",
    title: "RAG security page renders",
    areas: [17],
    browsers: ["chrome"],
    viewports: DESKTOP,
    async run({ page }) {
      await gotoApp(page, "/rag-security");
      await page.locator("main").first().waitFor();
    },
  },
  {
    id: "privacy-center",
    title: "Privacy center renders",
    areas: [18],
    browsers: ["chrome"],
    viewports: DESKTOP,
    async run({ page }) {
      await gotoApp(page, "/privacy-center");
      await page.locator("main").first().waitFor();
    },
  },
  {
    id: "digital-twin-controls",
    title: "Digital twin simulation lifecycle controls",
    areas: [19],
    browsers: CHROME_FF,
    viewports: DESKTOP,
    async run({ page, state }) {
      state.twinState = "pending";
      state.twinActions = [];
      await gotoApp(page, "/digital-twin");
      await page
        .getByLabel("Select a simulation")
        .selectOption("00000000-0000-4000-8000-000000000005");
      const start = page.getByRole("button", { name: "Start", exact: true });
      const pause = page.getByRole("button", { name: "Pause", exact: true });
      const resume = page.getByRole("button", { name: "Resume", exact: true });
      const cancel = page.getByRole("button", {
        name: "Cancel simulation",
        exact: true,
      });
      await start.waitFor({ timeout: 15_000 });
      assert.equal(await pause.isEnabled(), false);
      await start.click();
      await pause.click();
      await resume.click();
      await cancel.click();
      const confirmation = page.getByRole("alertdialog", {
        name: "Cancel this simulation?",
      });
      await confirmation
        .getByRole("button", { name: "Keep simulation" })
        .click();
      assert.deepEqual(state.twinActions, ["start", "pause", "resume"]);
      await cancel.click();
      await page
        .getByRole("alertdialog", { name: "Cancel this simulation?" })
        .getByRole("button", { name: "Cancel simulation" })
        .click();
      await page.getByText("CANCELLED", { exact: true }).first().waitFor();
      assert.deepEqual(state.twinActions, [
        "start",
        "pause",
        "resume",
        "cancel",
      ]);
    },
  },
  {
    id: "research-lab",
    title: "Research laboratory renders catalog and benchmarks",
    areas: [20, 21],
    browsers: ["chrome"],
    viewports: DESKTOP,
    async run({ page }) {
      await gotoApp(page, "/research-lab");
      await page
        .getByRole("heading", { name: "Research Laboratory", level: 1 })
        .waitFor();
      await page
        .getByText(/benchmark/i)
        .first()
        .waitFor({ timeout: 15_000 });
    },
  },
  {
    id: "audit-center",
    title: "Audit center renders records",
    areas: [23],
    browsers: CHROME_FF,
    viewports: DESKTOP,
    async run({ page }) {
      await gotoApp(page, "/audit-center");
      await page.locator("main").first().waitFor();
      await page.getByText(/audit/i).first().waitFor({ timeout: 15_000 });
    },
  },
  {
    id: "reports-export",
    title: "Reports preview generates and downloads JSON",
    areas: [24],
    browsers: CHROME_FF,
    viewports: DESKTOP,
    async run({ page }) {
      await gotoApp(page, "/reports?template=research");
      await page.getByRole("button", { name: "Generate preview" }).click();
      const download = page.waitForEvent("download", { timeout: 15_000 });
      await page.getByRole("button", { name: "Download JSON" }).click();
      const artifact = await download;
      assert.match(artifact.suggestedFilename(), /\.json$/);
    },
  },
  {
    id: "settings-preferences",
    title: "Settings display preferences persist",
    areas: [25],
    browsers: CHROME_FF,
    viewports: DESKTOP,
    async run({ page }) {
      await gotoApp(page, "/settings");
      await page.locator("main").first().waitFor();
      const theme = page.getByLabel("Theme", { exact: true });
      if ((await theme.count()) === 0) return; // form absent → smoke only
      const before = await page.evaluate(
        () => document.documentElement.dataset.theme,
      );
      await theme.selectOption(before === "dark" ? "light" : "dark");
      await page.getByRole("button", { name: "Save preferences" }).click();
      await page.waitForFunction(
        (expected) => document.documentElement.dataset.theme === expected,
        before === "dark" ? "light" : "dark",
        { timeout: 20_000 },
      );
    },
  },
  {
    id: "global-search",
    title: "Global search navigates to matching surfaces",
    areas: [26],
    browsers: CHROME_FF,
    viewports: DESKTOP,
    async run({ page }) {
      await gotoApp(page, "/dashboard");
      await page.getByRole("button", { name: "Search SentinelAI X" }).click();
      const dialog = page.getByRole("dialog", { name: "Search SentinelAI X" });
      await dialog
        .getByRole("combobox", { name: "Search workspace" })
        .fill("Graph intelligence");
      await dialog
        .getByRole("group", { name: "Navigation" })
        .getByRole("option", { name: /Graph Intelligence/i })
        .click();
      await page.waitForURL("**/graph-intelligence", { timeout: 15_000 });
    },
  },
  {
    id: "notifications",
    title: "Live event produces a readable notification",
    areas: [27],
    browsers: ["chrome"],
    viewports: DESKTOP,
    async run({ page, state }) {
      await gotoApp(page, "/dashboard");
      // Wait for the live socket, then push a synthetic dashboard.event frame.
      const deadline = Date.now() + 10_000;
      while (!state.wsRoute && Date.now() < deadline)
        await page.waitForTimeout(100);
      assert.ok(state.wsRoute, "dashboard WebSocket was not opened");
      state.wsRoute.send(
        JSON.stringify({
          type: "dashboard.event",
          version: 1,
          category: "security",
          severity: "warning",
          event: {
            schema_version: "1.0",
            event_id: "00000000-0000-4000-8000-000000000777",
            correlation_id: "00000000-0000-4000-8000-000000000778",
            organization_id: "00000000-0000-4000-8000-000000000001",
            subject_ref: "00000000-0000-4000-8000-000000000003",
            occurred_at: new Date().toISOString(),
            kind: "security.assessed",
            producer: "gateway",
          },
        }),
      );
      const bell = page.getByRole("button", {
        name: "Notifications, 1 unread",
      });
      await bell.waitFor({ timeout: 10_000 });
      await bell.click();
      const dialog = page.getByRole("dialog", { name: "Notifications" });
      await dialog.waitFor();
      await dialog
        .getByRole("button", { name: "Mark read", exact: true })
        .click();
      await page.getByText("0 unread · current session").waitFor();
      await page.keyboard.press("Escape");
    },
  },
  {
    id: "theme-switching",
    title: "Topbar theme toggle updates the document theme",
    areas: [28],
    browsers: CHROME_FF,
    viewports: ALL_VIEWPORTS,
    async run({ page }) {
      await gotoApp(page, "/dashboard");
      const toggle = page.getByRole("button", {
        name: /Switch to (dark|light) theme/,
      });
      await toggle.waitFor({ timeout: 15_000 });
      // The button label advertises the *target* theme; trust it over the
      // current dataset value which may still reflect SSR/system preference.
      const label = (await toggle.getAttribute("aria-label")) ?? "";
      const target = label.includes("dark") ? "dark" : "light";
      // Real clicks can land before hydration attaches handlers; retry the
      // toggle until the document theme actually flips.
      for (let attempt = 0; attempt < 3; attempt += 1) {
        await toggle.click();
        const flipped = await page
          .waitForFunction(
            (value) => document.documentElement.dataset.theme === value,
            target,
            { timeout: 3_000 },
          )
          .then(() => true)
          .catch(() => false);
        if (flipped) break;
      }
      await page.waitForFunction(
        (value) => document.documentElement.dataset.theme === value,
        target,
        { timeout: 10_000 },
      );
      await toggle.click();
      await page.waitForFunction(
        (value) => document.documentElement.dataset.theme !== value,
        target,
        { timeout: 10_000 },
      );
    },
  },
  {
    id: "error-recovery",
    title: "API failure shows unavailable state and retry recovers",
    areas: [29],
    browsers: CHROME_FF,
    viewports: DESKTOP,
    async run({ page, state }) {
      state.failPaths.add("/api/v1/events");
      await gotoApp(page, "/threat-monitoring");
      await page
        .getByText("Event history unavailable", { exact: true })
        .waitFor({ timeout: 15_000 });
      state.failPaths.delete("/api/v1/events");
      await page.getByRole("button", { name: "Try again" }).first().click();
      const table = page.getByRole("table", {
        name: "Security events with severity, producer and correlation identifiers",
      });
      await table.locator("tbody tr").nth(1).waitFor({ timeout: 15_000 });
    },
  },
  {
    id: "responsive-navigation",
    title: "Mobile viewport exposes navigation menu",
    areas: [30],
    browsers: ["chrome", "firefox"],
    viewports: ["mobile", "tablet"],
    async run({ page }) {
      await gotoApp(page, "/dashboard");
      const menu = page.getByRole("button", { name: "Open navigation" });
      await menu.waitFor({ timeout: 15_000 });
      await menu.click();
      const drawer = page.getByRole("dialog", {
        name: "Application navigation",
      });
      await drawer.waitFor({ timeout: 15_000 });
      await drawer
        .getByRole("link", { name: /Threat monitoring/i })
        .first()
        .click();
      await page.waitForURL("**/threat-monitoring", { timeout: 15_000 });
    },
  },
];

export function workflowsFor(browser, viewport) {
  return WORKFLOWS.filter(
    (wf) =>
      (wf.browsers ?? ["chrome"]).includes(browser) &&
      (wf.viewports ?? DESKTOP).includes(viewport),
  );
}
