import assert from "node:assert/strict";
import { mkdir, writeFile } from "node:fs/promises";
import { chromium } from "playwright-core";

const origin = process.env.SENTINEL_HANDOFF_URL ?? "http://127.0.0.1:3120";
assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/);
const output = "docs/screenshots";
const browser = await chromium.launch({ channel: "chrome" });
const viewport = { width: 1440, height: 900 };
const context = await browser.newContext({
  baseURL: origin,
  viewport,
  colorScheme: "dark",
  reducedMotion: "reduce",
  timezoneId: "Asia/Kolkata",
});
const page = await context.newPage();
const errors = [];
const captures = [];
page.on("pageerror", (error) => errors.push(error.message));

async function capture(path, file, provenance) {
  const heading = page.getByRole("heading", { level: 1 });
  await heading.waitFor();
  assert.equal(new URL(page.url()).pathname, path);
  const title = (await heading.innerText()).replace(/\s+/g, " ").trim();
  assert.doesNotMatch(title, /error|could not be rendered|not found/i);
  await page.evaluate(() => document.fonts.ready.then(() => true));
  await page.screenshot({
    path: `${output}/${file}.png`,
    animations: "disabled",
  });
  assert.deepEqual(errors, []);
  captures.push({
    path,
    file: `${file}.png`,
    title,
    provenance,
    viewport: page.viewportSize(),
  });
}

try {
  await mkdir(output, { recursive: true });
  await page.goto("/");
  await capture(
    "/",
    "design-system",
    "Design examples and illustrative values",
  );
  await page.goto("/login?returnTo=%2Fdashboard");
  await page.getByRole("button", { name: "Enter isolated preview" }).waitFor();
  await capture(
    "/login",
    "login-development-preview",
    "Development mock option, before sign-in",
  );
  await page.getByRole("button", { name: "Enter isolated preview" }).click();
  await page.waitForURL("**/dashboard");
  await page.getByText(/DEVELOPMENT MOCK · preview only/i).waitFor();
  await capture(
    "/dashboard",
    "dashboard-development-mock",
    "Development mock identity, protected data unavailable",
  );

  const primary = page.getByRole("navigation", { name: "Primary" });
  const routes = await primary
    .locator("a[href]")
    .evaluateAll((links) => links.map((link) => link.getAttribute("href")));
  assert.equal(routes.length, 16);
  for (const path of routes.filter((route) => route !== "/dashboard")) {
    await primary.locator(`a[href="${path}"]`).click();
    await page.waitForURL(`**${path}`);
    await page.getByText(/DEVELOPMENT MOCK · preview only/i).waitFor();
    let provenance = "Development mock identity, protected data unavailable";
    if (path === "/graph-intelligence") {
      await page.locator(".gi-canvas canvas").first().waitFor();
      provenance = "Development mock identity, committed synthetic graph";
    }
    if (
      [
        "/digital-twin",
        "/research-lab",
        "/reports",
        "/rag-security",
        "/privacy-center",
        "/explainable-ai",
        "/mcp-security",
      ].includes(path)
    ) {
      provenance =
        "Development mock identity, local recorded or synthetic material where displayed";
    }
    await capture(path, `${path.slice(1)}-development-mock`, provenance);
  }

  await primary.locator('a[href="/graph-intelligence"]').click();
  await page.waitForURL("**/graph-intelligence");
  await page.locator(".gi-canvas canvas").first().waitFor();
  await page.locator(".gi-canvas").scrollIntoViewIfNeeded();
  await capture(
    "/graph-intelligence",
    "graph-canvas-synthetic-fixture",
    "Committed deterministic synthetic graph canvas",
  );

  await primary.locator('a[href="/dashboard"]').click();
  await page.waitForURL("**/dashboard");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "Open navigation" }).click();
  await page.getByRole("dialog", { name: "Application navigation" }).waitFor();
  await page.keyboard.press("Escape");
  await page
    .getByRole("dialog", { name: "Application navigation" })
    .waitFor({ state: "hidden" });
  await capture(
    "/dashboard",
    "dashboard-mobile-development-mock",
    "Development mock identity at mobile width",
  );

  await writeFile(
    `${output}/manifest.json`,
    JSON.stringify(
      {
        capturedAt: new Date().toISOString(),
        origin,
        chromium: browser.version(),
        environment:
          "Local Next.js development build with explicitly enabled mock authentication",
        captures,
      },
      null,
      2,
    ) + "\n",
  );
  console.log(
    `Captured ${captures.length} rendered views in Chrome ${browser.version()}.`,
  );
} finally {
  await browser.close();
}
