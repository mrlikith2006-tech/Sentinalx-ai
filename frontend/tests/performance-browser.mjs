import { chromium } from "playwright-core";
import {
  availableParallelism,
  arch,
  cpus,
  platform,
  release,
  totalmem,
} from "node:os";
import { readFile, readdir } from "node:fs/promises";
import { gzipSync } from "node:zlib";
import { performance } from "node:perf_hooks";

const origin = process.env.SENTINEL_PERF_URL ?? "http://127.0.0.1:3114";
if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(origin))
  throw new Error("Use a loopback performance server.");
const repetitions = Number(process.env.SENTINEL_PERF_RUNS ?? "3");
const requested = process.argv.slice(2);
const routes = ["/", "/threat-monitoring", "/graph-intelligence"].filter(
  (path) => !requested.length || requested.includes(path),
);
if (
  !Number.isInteger(repetitions) ||
  repetitions < 1 ||
  repetitions > 10 ||
  !routes.length
) {
  throw new Error(
    "Select one to ten repetitions and at least one supported route.",
  );
}
const id = (value) =>
  "00000000-0000-4000-8000-" + String(value).padStart(12, "0");
const organization = id(1);
const event = (index) => ({
  schema_version: "1.0",
  event_id: id(1000 + index),
  correlation_id: id(5000 + index),
  organization_id: organization,
  subject_ref: id(3),
  occurred_at: new Date(Date.now() - 30_000 + index * 10).toISOString(),
  kind: "security.assessed",
  producer: "gateway",
});
const envelope = (data) => ({ data, request_id: id(8) });
const collection = (items) => ({
  items,
  offset: 0,
  limit: 100,
  has_more: false,
});
const rows = Array.from({ length: 100 }, (_, index) => event(index));
const pack = {};
for (const name of await readdir(".next/static/chunks")) {
  if (!/\.(?:js|css)$/.test(name)) continue;
  const bytes = await readFile(".next/static/chunks/" + name);
  const ext = name.endsWith(".js") ? "js" : "css";
  const total = (pack[ext] ??= { files: 0, bytes: 0, gzipBytes: 0 });
  total.files++;
  total.bytes += bytes.length;
  total.gzipBytes += gzipSync(bytes).length;
}
const browser = await chromium.launch({ channel: "chrome" });

function observers() {
  const sample = (window.performanceSample = {
    lcp: null,
    cls: 0,
    longestInteraction: null,
    ready: {},
    tasks: [],
    shifts: [],
  });
  const observe = (type, callback, extra = {}) => {
    if (PerformanceObserver.supportedEntryTypes.includes(type))
      new PerformanceObserver(callback).observe({
        type,
        buffered: true,
        ...extra,
      });
  };
  observe("largest-contentful-paint", (list) => {
    sample.lcp = list.getEntries().at(-1)?.startTime ?? sample.lcp;
  });
  let windowStart = 0;
  let previousShift = 0;
  let shifts = 0;
  observe("layout-shift", (list) => {
    for (const shift of list.getEntries()) {
      if (shift.hadRecentInput) continue;
      if (
        !previousShift ||
        shift.startTime - previousShift > 1000 ||
        shift.startTime - windowStart > 5000
      ) {
        shifts = 0;
        windowStart = shift.startTime;
      }
      previousShift = shift.startTime;
      shifts += shift.value;
      sample.cls = Math.max(sample.cls, shifts);
      if (sample.shifts.length < 16)
        sample.shifts.push({
          at: shift.startTime,
          value: shift.value,
          elements: shift.sources.map(
            ({ node, previousRect, currentRect }) => ({
              element:
                node?.nodeType === 1
                  ? (node.getAttribute("class") ?? node.nodeName)
                  : node?.parentElement?.nodeName,
              from: [previousRect.x, previousRect.y],
              to: [currentRect.x, currentRect.y],
            }),
          ),
        });
    }
  });
  observe(
    "event",
    (list) => {
      for (const entry of list.getEntries())
        if (entry.interactionId) {
          sample.longestInteraction = Math.max(
            sample.longestInteraction ?? 0,
            entry.duration,
          );
        }
    },
    { durationThreshold: 16 },
  );
  observe("longtask", (list) => {
    sample.tasks.push(
      ...list
        .getEntries()
        .map(({ startTime, duration }) => ({ startTime, duration })),
    );
  });
  const selectors = {
    chart: ".tm-chart-grid svg[role='img']",
    graph: ".gi-canvas canvas",
    table:
      ".tm-event-table tbody tr:nth-child(50), #tm-events-title ~ table tbody tr:nth-child(50), .tm-events-panel tbody tr:nth-child(50)",
  };
  const detect = () => {
    for (const [name, selector] of Object.entries(selectors)) {
      if (
        sample.ready[name] === undefined &&
        document.querySelector(selector)
      ) {
        sample.ready[name] = null;
        requestAnimationFrame(() =>
          requestAnimationFrame(() => {
            sample.ready[name] = performance.now();
          }),
        );
      }
    }
  };
  new MutationObserver(detect).observe(document, {
    childList: true,
    subtree: true,
  });
}

async function measure(path, size) {
  const context = await browser.newContext({
    viewport: size,
    reducedMotion: "reduce",
    colorScheme: "dark",
  });
  const page = await context.newPage();
  let socket;
  await page.addInitScript(observers);
  await page.route("**/auth/session", (route) =>
    route.fulfill({
      json: {
        session_id: "performance-fixture",
        authenticated_at: new Date().toISOString(),
        expires_at: new Date(Date.now() + 300_000).toISOString(),
        user: {
          subject_id: "performance-fixture",
          display_name: "Performance fixture",
        },
        organizations: [
          {
            organization_id: organization,
            display_name: "Synthetic measurements",
          },
        ],
        active_organization_id: organization,
        roles: [],
        permissions: [],
      },
    }),
  );
  await page.route("**/api/v1/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    const payload =
      path === "/api/v1/events" ? collection(rows) : collection([]);
    return route.fulfill({ json: envelope(payload) });
  });
  await page.routeWebSocket("**/events/ws", (route) => {
    socket = route;
    route.send(JSON.stringify({ type: "dashboard.connected", version: 1 }));
  });
  try {
    const cdp = await context.newCDPSession(page);
    await cdp.send("Performance.enable");
    await page.goto(origin + path);
    await page.getByRole("heading", { level: 1 }).first().waitFor();
    await page.waitForTimeout(1600);
    const initial = await page.evaluate(() => {
      const navigation = performance.getEntriesByType("navigation")[0];
      const scripts = performance
        .getEntriesByType("resource")
        .filter((entry) => new URL(entry.name).pathname.endsWith(".js"));
      return {
        load: navigation.loadEventEnd,
        domContentLoaded: navigation.domContentLoadedEventEnd,
        lcp: window.performanceSample.lcp,
        cls: window.performanceSample.cls,
        scriptBytes: scripts.reduce(
          (sum, entry) => sum + entry.encodedBodySize,
          0,
        ),
        scripts: scripts.length,
        ready: { ...window.performanceSample.ready },
        shifts: window.performanceSample.shifts,
      };
    });
    const heap = await cdp.send("Runtime.getHeapUsage");
    const dom = await cdp.send("Memory.getDOMCounters");
    let live;
    let navigation;
    let components;
    if (path.startsWith("/threat")) {
      const table = page.getByRole("table", {
        name: "Security events with severity, producer and correlation identifiers",
      });
      await table.locator("tbody tr").nth(49).waitFor();
      components = await page.evaluate(() => ({
        ...window.performanceSample.ready,
        eventResponse: performance
          .getEntriesByType("resource")
          .find((entry) => new URL(entry.name).pathname === "/api/v1/events")
          ?.responseEnd,
      }));
      components.mountedRows = await table.locator("tbody tr").count();
      if (!socket) throw new Error("Synthetic live socket did not connect.");
      const burstStart = await page.evaluate(() => performance.now());
      const start = performance.now();
      for (let index = 100; index < 225; index++)
        socket.send(
          JSON.stringify({
            type: "dashboard.event",
            version: 1,
            category: "security",
            severity: "info",
            event: event(index),
          }),
        );
      await page.getByText(/^225 matching records shown/).waitFor();
      const burst = performance.now() - start;
      await page.waitForTimeout(200);
      live = await page.evaluate(
        (from) => ({
          longTasks: window.performanceSample.tasks.filter(
            (row) => row.startTime >= from,
          ).length,
          longTaskMs: window.performanceSample.tasks
            .filter((row) => row.startTime >= from)
            .reduce((sum, row) => sum + row.duration, 0),
        }),
        burstStart,
      );
      Object.assign(live, {
        burstToResultsMs: burst,
        mountedRows: await table.locator("tbody tr").count(),
      });
      await page.getByRole("button", { name: "Search SentinelAI X" }).click();
      await page.keyboard.press("Escape");
      if (size.width > 780) {
        const startNavigation = performance.now();
        await page
          .getByRole("navigation", { name: "Primary" })
          .getByRole("link", { name: "Graph Intelligence" })
          .click();
        await page
          .getByRole("heading", { level: 1, name: "Graph intelligence" })
          .waitFor();
        navigation = performance.now() - startNavigation;
      }
    }
    if (path === "/graph-intelligence") {
      const canvas = page.locator(".gi-canvas");
      await canvas.scrollIntoViewIfNeeded();
      await canvas.locator("canvas").first().waitFor();
      components = await page.evaluate(() => ({
        ...window.performanceSample.ready,
        fixtureResponse: performance
          .getEntriesByType("resource")
          .find(
            (entry) =>
              new URL(entry.name).pathname ===
              "/fixtures/graph-synthetic-demo.json",
          )?.responseEnd,
      }));
      await page.getByRole("button", { name: "Zoom in" }).click();
    }
    return {
      path,
      ...size,
      ...initial,
      heapBytes: heap.usedSize,
      domNodes: dom.nodes,
      live,
      navigation,
      components,
      interaction: await page.evaluate(
        () => window.performanceSample.longestInteraction,
      ),
    };
  } finally {
    await context.close();
  }
}

try {
  const results = [];
  for (const path of routes)
    for (let run = 0; run < repetitions; run++) {
      results.push(await measure(path, { width: 1366, height: 768 }));
    }
  if (routes.includes("/threat-monitoring"))
    results.push(
      await measure("/threat-monitoring", { width: 390, height: 844 }),
    );
  console.log(
    JSON.stringify(
      {
        system: {
          platform: platform(),
          release: release(),
          arch: arch(),
          model: cpus()[0]?.model,
          threads: cpus().length,
          available: availableParallelism(),
          memoryBytes: totalmem(),
          node: process.version,
          chromium: browser.version(),
        },
        pack,
        results,
      },
      null,
      2,
    ),
  );
} finally {
  await browser.close();
}
