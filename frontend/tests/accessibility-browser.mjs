import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { chromium } from "playwright-core";

const require = createRequire(import.meta.url);
const baseURL = process.env.SENTINEL_A11Y_URL ?? "http://127.0.0.1:3108";
const viewports = [
  [1440, 900],
  [1366, 768],
  [1280, 720],
  [1024, 768],
  [768, 1024],
  [390, 844],
  [320, 568],
];
const desktop = { width: 1366, height: 768 };
const routes = [
  "/dashboard",
  "/threat-monitoring",
  "/agent-management",
  "/behavioral-intelligence",
  "/graph-intelligence",
  "/risk-analysis",
  "/explainable-ai",
  "/zero-trust",
  "/mcp-security",
  "/rag-security",
  "/privacy-center",
  "/audit-center",
  "/digital-twin",
  "/research-lab",
  "/reports",
  "/settings",
];
const filter = process.argv.slice(2);
const selected = (path) => !filter.length || filter.includes(path);
const channel = process.env.SENTINEL_BROWSER_CHANNEL;
const browser = process.env.SENTINEL_A11Y_CDP
  ? await chromium.connectOverCDP(process.env.SENTINEL_A11Y_CDP)
  : await chromium.launch(channel ? { channel } : {});
const reflow = [];
const accessibility = [];
const runtime = [];
let layouts = 0;
let scans = 0;
let keyboardScenarios = 0;

async function scan(page, theme, width, path) {
  if (!(await page.evaluate(() => Boolean(window.axe)))) {
    await page.addScriptTag({ path: require.resolve("axe-core/axe.min.js") });
  }
  const result = await page.evaluate(() =>
    window.axe.run(
      { exclude: ["nextjs-portal"] },
      {
        runOnly: {
          type: "tag",
          values: [
            "wcag2a",
            "wcag2aa",
            "wcag21a",
            "wcag21aa",
            "wcag22aa",
            "best-practice",
          ],
        },
        resultTypes: ["violations"],
      },
    ),
  );
  scans++;
  for (const violation of result.violations) {
    accessibility.push({
      path,
      theme,
      width,
      rule: violation.id,
      count: violation.nodes.length,
      examples: violation.nodes
        .slice(0, 4)
        .map(({ target, failureSummary }) => ({ target, failureSummary })),
    });
  }
}

async function checkPage(page, theme, path) {
  await page.getByRole("heading", { level: 1 }).first().waitFor();
  await page.waitForFunction(
    (expected) => document.documentElement.dataset.theme === expected,
    theme,
  );
  for (const [width, height] of viewports) {
    await page.setViewportSize({ width, height });
    const measurement = await page.evaluate(async () => {
      await document.fonts.ready;
      await new Promise((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(resolve)),
      );
      const { clientWidth, scrollWidth } = document.documentElement;
      return {
        overflow: scrollWidth - clientWidth,
        examples:
          scrollWidth > clientWidth
            ? [...document.querySelectorAll("body *")]
                .filter((element) => {
                  const bounds = element.getBoundingClientRect();
                  if (!bounds.width || bounds.right <= clientWidth + 1)
                    return false;
                  return !element.closest(
                    ".sx-table-scroll, pre, .sx-tab-list",
                  );
                })
                .slice(0, 8)
                .map(
                  (element) => element.getAttribute("class") || element.tagName,
                )
            : [],
      };
    });
    layouts++;
    if (measurement.overflow > 1)
      reflow.push({ path, width, height, theme, ...measurement });
    if (width === 320 || width === 1366) await scan(page, theme, width, path);
  }
}

async function checkKeyboard(page, theme) {
  await page.setViewportSize({ width: 390, height: 844 });
  const menu = page.getByRole("button", { name: "Open navigation" });
  await menu.focus();
  await page.keyboard.press("Enter");
  const navigation = page.getByRole("dialog", {
    name: "Application navigation",
  });
  await navigation.waitFor();
  assert.equal(
    await navigation
      .getByRole("button", { name: "Close dialog" })
      .evaluate((node) => node === document.activeElement),
    true,
  );
  await page.keyboard.press("Shift+Tab");
  assert.equal(
    await navigation
      .getByRole("link", { name: "Settings" })
      .evaluate((node) => node === document.activeElement),
    true,
  );
  await page.keyboard.press("Tab");
  assert.equal(
    await navigation
      .getByRole("button", { name: "Close dialog" })
      .evaluate((node) => node === document.activeElement),
    true,
  );
  await scan(page, theme, 390, "/dashboard#mobile-navigation");
  await page.keyboard.press("Escape");
  await navigation.waitFor({ state: "hidden" });
  await page.waitForFunction(
    () =>
      document.activeElement?.getAttribute("aria-label") === "Open navigation",
  );
  keyboardScenarios++;

  const search = page.getByRole("button", { name: "Search SentinelAI X" });
  await search.focus();
  await page.keyboard.press("Enter");
  const searchDialog = page.getByRole("dialog", {
    name: "Search SentinelAI X",
  });
  await searchDialog
    .getByRole("combobox", { name: "Search workspace" })
    .waitFor();
  assert.equal(
    await searchDialog
      .getByRole("combobox", { name: "Search workspace" })
      .evaluate((node) => node === document.activeElement),
    true,
  );
  await page.keyboard.type("dashboard");
  await searchDialog
    .getByRole("listbox", { name: "Search results" })
    .getByRole("option")
    .first()
    .waitFor();
  await page.keyboard.press("ArrowDown");
  await scan(page, theme, 390, "/dashboard#search");
  await page.keyboard.press("Escape");
  await searchDialog.waitFor({ state: "hidden" });
  await page.waitForFunction(
    () =>
      document.activeElement?.getAttribute("aria-label") ===
      "Search SentinelAI X",
  );
  keyboardScenarios++;

  const notices = page.getByRole("button", { name: "Notifications, 0 unread" });
  await notices.focus();
  await page.keyboard.press("Space");
  const notifications = page.getByRole("dialog", { name: "Notifications" });
  await notifications.getByRole("combobox", { name: "Read state" }).waitFor();
  await scan(page, theme, 390, "/dashboard#notifications");
  await page.keyboard.press("Escape");
  await notifications.waitFor({ state: "hidden" });
  await page.waitForFunction(
    () =>
      document.activeElement?.getAttribute("aria-label") ===
      "Notifications, 0 unread",
  );
  keyboardScenarios++;
}

try {
  for (const theme of ["dark", "light"]) {
    const context = await browser.newContext({
      viewport: desktop,
      colorScheme: theme,
      reducedMotion: "reduce",
      baseURL,
    });
    try {
      const page = await context.newPage();
      page.on("pageerror", (error) =>
        runtime.push({
          path: new URL(page.url()).pathname,
          theme,
          message: error.message,
        }),
      );
      page.on("console", (event) => {
        const message = event.text();
        if (
          /same key|different aspect ratio|scroll-behavior: smooth|custom wheel sensitivity/.test(
            message,
          )
        ) {
          runtime.push({ path: new URL(page.url()).pathname, theme, message });
        }
      });
      await page.goto("/login?returnTo=%2Fdashboard");
      const enter = page.getByRole("button", {
        name: "Enter isolated preview",
      });
      await enter.waitFor();
      if (selected("/login")) await checkPage(page, theme, "/login");
      await page.setViewportSize(desktop);
      await enter.click();
      await page.waitForURL("**/dashboard");
      if (theme === "light") {
        const switchTheme = page.getByRole("button", {
          name: "Switch to light theme",
        });
        if (await switchTheme.isVisible()) await switchTheme.click();
      }
      await page.waitForFunction(
        (expected) => document.documentElement.dataset.theme === expected,
        theme,
      );
      assert.equal(
        await page.evaluate(
          () => matchMedia("(prefers-reduced-motion: reduce)").matches,
        ),
        true,
      );
      if (selected("/dashboard")) {
        await checkPage(page, theme, "/dashboard");
        await checkKeyboard(page, theme);
      }
      for (const route of routes.slice(1).filter(selected)) {
        await page.setViewportSize(desktop);
        await page.locator(`.app-sidebar a[href="${route}"]`).click();
        await page.waitForURL(`**${route}`);
        await checkPage(page, theme, route);
      }
      if (selected("/workspace")) {
        await page.setViewportSize(desktop);
        await page.getByRole("button", { name: /user profile menu/i }).click();
        await page.getByRole("link", { name: "Workspace identity" }).click();
        await page.waitForURL("**/workspace");
        await checkPage(page, theme, "/workspace");
      }
      for (const route of ["/", "/access-denied", "/components"].filter(
        selected,
      )) {
        await page.goto(route);
        await checkPage(page, theme, route);
      }
    } finally {
      await context.close();
    }
  }
} finally {
  await browser.close();
  console.log(
    JSON.stringify(
      { layouts, scans, keyboardScenarios, reflow, accessibility, runtime },
      null,
      2,
    ),
  );
  if (reflow.length || accessibility.length || runtime.length)
    process.exitCode = 1;
}
