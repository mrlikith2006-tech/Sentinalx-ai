import assert from "node:assert/strict";
import { chromium } from "playwright-core";

// Only localhost and in-browser synthetic route handlers are used.
const origin = process.env.SENTINEL_SECURITY_URL ?? "http://127.0.0.1:3110";
assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/);
// SENTINEL_BROWSER_CHANNEL selects a branded channel ("chrome"/"msedge");
// unset launches the bundled chromium — required on CI runners.
const channel = process.env.SENTINEL_BROWSER_CHANNEL;
const browser = await chromium.launch(channel ? { channel } : {});
const context = await browser.newContext({ baseURL: origin });
const page = await context.newPage();
const firstRef = "00000000-0000-4000-8000-000000000011";
const secondRef = "00000000-0000-4000-8000-000000000022";
const requestId = "00000000-0000-4000-8000-000000000033";
const errors = [];
let active = "fixture-one";
let verified = false;
let markSwitch;
const switchRequested = new Promise((resolve) => {
  markSwitch = resolve;
});
let releaseSwitch;
const holdSwitch = new Promise((resolve) => {
  releaseSwitch = resolve;
});
let agentRequests = 0;
const session = () => ({
  session_id: "opaque-fixture-session",
  authenticated_at: new Date().toISOString(),
  expires_at: new Date(Date.now() + 300_000).toISOString(),
  user: {
    subject_id: "fixture-user",
    display_name: "Fixture operator",
    email: "fixture@example.invalid",
  },
  organizations: [
    { organization_id: "fixture-one", display_name: "First fixture" },
    { organization_id: "fixture-two", display_name: "Second fixture" },
  ],
  active_organization_id: active,
  roles: [],
  permissions: [],
});
page.on("pageerror", (error) => errors.push(error.message));
page.on("console", (message) => {
  if (/violates the following Content Security Policy/.test(message.text()))
    errors.push(message.text());
});

try {
  await page.route("**/auth/session", (route) =>
    verified
      ? route.fulfill({ json: session() })
      : route.fulfill({ status: 401, json: {} }),
  );
  await page.route("**/auth/logout", async (route) => {
    assert.equal(route.request().method(), "POST");
    assert.equal(route.request().headers()["content-type"], "application/json");
    verified = false;
    await route.fulfill({ status: 204 });
  });
  await page.route("**/auth/organization", async (route) => {
    assert.deepEqual(route.request().postDataJSON(), {
      organization_id: "fixture-two",
    });
    markSwitch();
    await holdSwitch;
    active = "fixture-two";
    await route.fulfill({ json: session() });
  });
  await page.route("**/api/v1/**", (route) => {
    if (new URL(route.request().url()).pathname !== "/api/v1/agents") {
      return route.fulfill({ status: 501, json: {} });
    }
    agentRequests++;
    const id = active === "fixture-one" ? firstRef : secondRef;
    return route.fulfill({
      json: {
        data: {
          items: [{ id, agent_ref: id, created_at: "2026-12-10T00:00:00Z" }],
          offset: 0,
          limit: 25,
          has_more: false,
        },
        request_id: requestId,
      },
    });
  });

  const login = await page.goto("/login");
  const headers = login.headers();
  assert.match(headers["content-security-policy"], /frame-ancestors 'none'/);
  assert.match(headers["content-security-policy"], /connect-src 'self'/);
  assert.doesNotMatch(headers["content-security-policy"], /unsafe-eval/);
  assert.equal(headers["referrer-policy"], "no-referrer");
  assert.equal(headers["x-content-type-options"], "nosniff");
  await page
    .getByRole("button", { name: "Continue with organization SSO" })
    .waitFor();
  assert.equal(
    await page.getByRole("button", { name: "Enter isolated preview" }).count(),
    0,
  );
  assert.equal(agentRequests, 0);

  verified = true;
  await page.goto("/agent-management");
  await page.getByRole("link", { name: firstRef }).waitFor();
  await page
    .locator(".app-topbar-organization select")
    .selectOption("fixture-two");
  await page.getByText("Verifying your session", { exact: true }).waitFor();
  await switchRequested;
  assert.equal(await page.getByRole("link", { name: firstRef }).count(), 0);
  const beforeSwitch = agentRequests;
  releaseSwitch();
  await page.getByRole("link", { name: secondRef }).waitFor();
  assert.equal(await page.getByRole("link", { name: firstRef }).count(), 0);
  assert.ok(agentRequests > beforeSwitch);

  await page.getByRole("button", { name: /user profile menu/i }).click();
  const profile = page.getByRole("dialog", { name: "User profile" });
  assert.ok((await profile.innerText()).includes("•••@•••"));
  assert.ok(!(await profile.innerText()).includes("fixture@example.invalid"));
  await profile.getByRole("button", { name: "Sign out" }).click();
  await page.waitForURL("**/login");
  assert.equal(await page.getByRole("link", { name: secondRef }).count(), 0);
  const beforeLogout = agentRequests;
  await page.goto("/agent-management");
  await page.waitForURL("**/login?returnTo=*");
  assert.equal(agentRequests, beforeLogout);
  assert.deepEqual(errors, []);
  console.log(
    "Production headers, mock isolation, organization transition, masked identity, and post-logout protected access passed.",
  );
} catch (error) {
  // Only synthetic fixture responses are available in this browser context.
  console.error({
    path: new URL(page.url()).pathname,
    agentRequests,
    errors,
    view: (
      await page
        .locator("main")
        .first()
        .innerText({ timeout: 1000 })
        .catch(() => "")
    ).slice(0, 450),
  });
  throw error;
} finally {
  releaseSwitch();
  await browser.close();
}
