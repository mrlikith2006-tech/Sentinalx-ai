/**
 * Phase 7 Playwright workflow runner.
 *
 * Usage:
 *   node tests/e2e/run.mjs [--base-url http://localhost:3118]
 *                          [--mode mock|live] [--suite smoke|workflows|all]
 *                          [--browser chrome|msedge|chromium|firefox|webkit]
 *                          [--viewport desktop|laptop|tablet|mobile]
 *                          [--artifacts <dir>]
 *
 * `--mode=mock` (default) installs the synthetic route mocks from
 * fixtures.mjs — Phase 7 scope. `--mode=live` installs nothing and is only
 * for authorized environments (Phase 8, SENTINEL_E2E_URL).
 *
 * Artifacts (screenshots, traces, report.json) are written only for tests
 * that actually executed in a real browser.
 */
import assert from "node:assert/strict";
import { mkdir, writeFile } from "node:fs/promises";
import { resolve } from "node:path";
import { installMocks, createMockState } from "./fixtures.mjs";
import { SMOKE_ROUTES, WORKFLOWS, workflowsFor } from "./workflows.mjs";

const FRONTEND = resolve(import.meta.dirname, "..", "..");

// playwright-core resolves bundled browsers via PLAYWRIGHT_BROWSERS_PATH;
// this repo keeps them under .test-dist/playwright-browsers.
if (!process.env.PLAYWRIGHT_BROWSERS_PATH) {
  const bundled = resolve(FRONTEND, ".test-dist", "playwright-browsers");
  const { statSync } = await import("node:fs");
  if (statSync(bundled).isDirectory())
    process.env.PLAYWRIGHT_BROWSERS_PATH = bundled;
}
// playwright-core resolves its browser registry at import time, so the
// environment override above must happen before this dynamic import.
const { chromium, firefox, webkit } = await import("playwright-core");

const args = process.argv.slice(2);
const arg = (name, fallback) => {
  const index = args.indexOf(`--${name}`);
  return index >= 0 ? args[index + 1] : fallback;
};
const has = (name) => args.includes(`--${name}`);

const mode = arg("mode", "mock");
assert.ok(["mock", "live"].includes(mode));
const baseURL = arg("base-url", "http://localhost:3118");
// Mock mode is loopback-only by construction. Live mode may target an
// authorized non-loopback environment (Phase 8); the pytest guard in
// tests/conftest.py is the enforcement point for that decision.
assert.match(
  baseURL,
  mode === "mock"
    ? /^http:\/\/(localhost|127\.0\.0\.1):\d+$/
    : /^https?:\/\//,
);
const suite = arg("suite", "all");
assert.ok(["smoke", "workflows", "all"].includes(suite));
const onlyBrowser = arg("browser", null);
const onlyViewport = arg("viewport", null);
const onlyTest = arg("only", null);
const stamp = new Date().toISOString().replace(/[:.]/g, "-");
const artifacts = resolve(
  arg("artifacts", resolve(FRONTEND, "test-artifacts", `e2e-${stamp}`)),
);

const VIEWPORTS = {
  desktop: { width: 1440, height: 900 },
  laptop: { width: 1366, height: 768 },
  tablet: { width: 768, height: 1024 },
  mobile: { width: 390, height: 844 },
};
const BROWSER_LAUNCH = {
  chrome: () => chromium.launch({ channel: "chrome" }),
  msedge: () => chromium.launch({ channel: "msedge" }),
  chromium: () => chromium.launch(),
  firefox: () => firefox.launch(),
  webkit: () => webkit.launch(),
};
const IS_CHROMIUM = new Set(["chrome", "msedge", "chromium"]);

// Execution plan: which browser×viewport combinations run which suite tier.
const PLAN = [
  { browser: "chrome", viewport: "desktop", suite: "all" },
  { browser: "chrome", viewport: "laptop", suite: "smoke" },
  { browser: "chrome", viewport: "tablet", suite: "smoke" },
  { browser: "chrome", viewport: "mobile", suite: "all" },
  { browser: "msedge", viewport: "desktop", suite: "smoke" },
  // Bundled chromium — used on CI where branded Chrome/Edge channels do
  // not exist. Mirrors the chrome viewport coverage.
  { browser: "chromium", viewport: "desktop", suite: "all" },
  { browser: "chromium", viewport: "laptop", suite: "smoke" },
  { browser: "chromium", viewport: "tablet", suite: "smoke" },
  { browser: "chromium", viewport: "mobile", suite: "all" },
  { browser: "firefox", viewport: "desktop", suite: "all" },
  { browser: "webkit", viewport: "desktop", suite: "smoke" },
];

const plan = PLAN.filter(
  (entry) =>
    (!onlyBrowser || entry.browser === onlyBrowser) &&
    (!onlyViewport || entry.viewport === onlyViewport),
);

const results = [];
const browserStatus = {};

async function record(entry, fn) {
  const started = Date.now();
  try {
    await fn();
    results.push({
      ...entry,
      status: "passed",
      durationMs: Date.now() - started,
    });
    console.log(`  PASS ${entry.browser}/${entry.viewport} ${entry.test}`);
  } catch (error) {
    results.push({
      ...entry,
      status: "failed",
      durationMs: Date.now() - started,
      error: String(error?.message ?? error).slice(0, 2000),
    });
    console.log(`  FAIL ${entry.browser}/${entry.viewport} ${entry.test}`);
    console.log(`       ${String(error?.message ?? error).split("\n")[0]}`);
  }
}

async function newPage(browser, viewportName) {
  const viewport = VIEWPORTS[viewportName];
  const touch = ["mobile", "tablet"].includes(viewportName);
  const context = await browser.newContext({
    baseURL,
    viewport,
    ...(touch && IS_CHROMIUM.has(currentBrowserName)
      ? { hasTouch: true, isMobile: true }
      : {}),
    acceptDownloads: true,
  });
  context.setDefaultTimeout(30_000);
  context.setDefaultNavigationTimeout(45_000);
  return { context, page: await context.newPage() };
}

let currentBrowserName = "chrome";

async function runSmoke(page, state, route, shotDir) {
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(route);
  await page.locator("main").first().waitFor({ timeout: 20_000 });
  await page.locator("h1").first().waitFor({ timeout: 10_000 });
  await page.waitForTimeout(300);
  await page.screenshot({
    path: resolve(shotDir, `${route.slice(1).replaceAll("/", "_")}.png`),
    fullPage: false,
  });
  assert.deepEqual(errors, [], `page errors on ${route}`);
}

async function runWorkflow(page, state, wf, shotDir) {
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  let tracePath = null;
  try {
    await wf.run({ page, state, assert });
    await page.waitForTimeout(150);
    assert.deepEqual(errors, [], `page errors during ${wf.id}`);
  } catch (error) {
    await page
      .screenshot({
        path: resolve(shotDir, `${wf.id}-failure.png`),
        fullPage: false,
      })
      .catch(() => {});
    throw error;
  } finally {
    if (errors.length) {
      await page
        .screenshot({
          path: resolve(shotDir, `${wf.id}-pageerror.png`),
        })
        .catch(() => {});
    }
  }
}

await mkdir(artifacts, { recursive: true });

for (const entry of plan) {
  currentBrowserName = entry.browser;
  let browser;
  try {
    browser = await BROWSER_LAUNCH[entry.browser]();
  } catch (error) {
    browserStatus[entry.browser] = {
      status: "blocked",
      reason: String(error?.message ?? error)
        .split("\n")[0]
        .slice(0, 400),
    };
    console.log(
      `BROWSER ${entry.browser}: blocked — ${browserStatus[entry.browser].reason}`,
    );
    for (const route of SMOKE_ROUTES)
      results.push({
        browser: entry.browser,
        viewport: entry.viewport,
        test: `smoke ${route}`,
        status: "blocked",
        reason: browserStatus[entry.browser].reason,
      });
    for (const wf of workflowsFor(entry.browser, entry.viewport))
      results.push({
        browser: entry.browser,
        viewport: entry.viewport,
        test: wf.id,
        status: "blocked",
        reason: browserStatus[entry.browser].reason,
      });
    continue;
  }
  browserStatus[entry.browser] = {
    status: "available",
    version: browser.version(),
  };
  console.log(`BROWSER ${entry.browser}: ${browser.version()}`);

  const runSmokeTier = entry.suite !== "workflows" && !onlyTest;
  const runWorkflowTier =
    entry.suite !== "smoke" &&
    (!onlyTest || SMOKE_ROUTES.includes(onlyTest) === false);

  if (runSmokeTier) {
    for (const route of SMOKE_ROUTES) {
      const shotDir = resolve(
        artifacts,
        entry.browser,
        entry.viewport,
        "smoke",
      );
      await mkdir(shotDir, { recursive: true });
      await record(
        {
          browser: entry.browser,
          viewport: entry.viewport,
          test: `smoke ${route}`,
        },
        async () => {
          const { context, page } = await newPage(browser, entry.viewport);
          const state =
            mode === "mock"
              ? await installMocks(page, createMockState())
              : null;
          try {
            await runSmoke(page, state, route, shotDir);
          } finally {
            await context.close();
          }
        },
      );
    }
  }

  if (runWorkflowTier) {
    for (const wf of workflowsFor(entry.browser, entry.viewport).filter(
      (wf) => !onlyTest || wf.id === onlyTest,
    )) {
      const shotDir = resolve(
        artifacts,
        entry.browser,
        entry.viewport,
        "workflows",
      );
      await mkdir(shotDir, { recursive: true });
      await record(
        {
          browser: entry.browser,
          viewport: entry.viewport,
          test: wf.id,
          areas: wf.areas,
        },
        async () => {
          const { context, page } = await newPage(browser, entry.viewport);
          const state =
            mode === "mock"
              ? await installMocks(page, createMockState())
              : null;
          await context.tracing.start({ screenshots: true, snapshots: true });
          try {
            await runWorkflow(page, state, wf, shotDir);
          } catch (error) {
            await context.tracing
              .stop({ path: resolve(shotDir, `${wf.id}-trace.zip`) })
              .catch(() => {});
            throw error;
          } finally {
            await context.close();
          }
        },
      );
    }
  }

  await browser.close();
}

const summary = {
  baseURL,
  mode,
  suite,
  generatedAt: new Date().toISOString(),
  browsers: browserStatus,
  totals: results.reduce(
    (acc, r) => ({ ...acc, [r.status]: (acc[r.status] ?? 0) + 1 }),
    {},
  ),
  results,
};
await writeFile(
  resolve(artifacts, "e2e-report.json"),
  JSON.stringify(summary, null, 2),
);
console.log(JSON.stringify(summary.totals));
console.log(`artifacts: ${artifacts}`);
if ((summary.totals.failed ?? 0) > 0) process.exitCode = 1;
