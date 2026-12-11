import assert from "node:assert/strict";
import test from "node:test";
import {
  AuthenticationError,
  type AuthSession,
  type AuthenticationProvider,
} from "../src/types/auth";
import {
  authenticatedScope,
  SessionController,
} from "../src/lib/auth/session-controller";
import {
  CookieSessionAuthenticationProvider,
  DevelopmentMockAuthenticationProvider,
  isDevelopmentMockEnabled,
  safeReturnPath,
  trustedLoginDestination,
  UnavailableAuthenticationProvider,
} from "../src/services/authentication";
import {
  authenticatedFetch,
  setAuthenticatedRequestScope,
} from "../src/services/authenticated-fetch";
import { maskedEmail, spreadsheetCell } from "../src/lib/privacy-presentation";

function makeSession(
  expiresAt = new Date(Date.now() + 10 * 60_000).toISOString(),
): AuthSession {
  return {
    sessionId: "session-ref-test",
    authenticatedAt: new Date().toISOString(),
    expiresAt,
    user: {
      subjectId: "subject-test",
      displayName: "Research Operator",
      email: "operator@example.invalid",
    },
    organizations: [
      { organizationId: "org-one", displayName: "Research Lab" },
      { organizationId: "org-two", displayName: "Security Group" },
    ],
    activeOrganizationId: "org-one",
    roles: ["SECURITY_RESEARCHER"],
    permissions: ["events.read"],
    source: "server",
  };
}

class FakeProvider implements AuthenticationProvider {
  readonly mode = "cookie-session" as const;
  session: AuthSession | null = makeSession();
  loginError: Error | null = null;
  readError: Error | null = null;
  logoutError: Error | null = null;
  organizationError: Error | null = null;
  logoutCalls = 0;
  selectedOrganization: string | null = null;

  async readSession() {
    if (this.readError) throw this.readError;
    return this.session;
  }
  async beginLogin() {
    if (this.loginError) throw this.loginError;
    return this.session;
  }
  async logout() {
    this.logoutCalls += 1;
    if (this.logoutError) throw this.logoutError;
    this.session = null;
  }
  async selectOrganization(organizationId: string) {
    if (this.organizationError) throw this.organizationError;
    this.selectedOrganization = organizationId;
    return { ...this.session!, activeOrganizationId: organizationId };
  }
}

test("initializes a verified session and exposes identity claims for display", async () => {
  const controller = new SessionController(new FakeProvider());
  await controller.initialize();
  assert.equal(controller.getSnapshot().status, "authenticated");
  assert.equal(
    controller.getSnapshot().session?.user.displayName,
    "Research Operator",
  );
  assert.deepEqual(controller.getSnapshot().session?.roles, [
    "SECURITY_RESEARCHER",
  ]);
  assert.equal(
    controller.getSnapshot().session?.activeOrganizationId,
    "org-one",
  );
  controller.dispose();
});

test("expired sessions clear identity and produce an expiration notice", async () => {
  const provider = new FakeProvider();
  provider.session = makeSession(new Date(Date.now() - 1_000).toISOString());
  const controller = new SessionController(provider);
  await controller.initialize();
  assert.equal(controller.getSnapshot().status, "expired");
  assert.equal(controller.getSnapshot().session, null);
  assert.equal(controller.getSnapshot().notice?.kind, "expired");
  controller.dispose();
});

test("near-expiry sessions announce the deadline and unauthorized responses expire the session", async () => {
  const provider = new FakeProvider();
  provider.session = makeSession(new Date(Date.now() + 30_000).toISOString());
  const controller = new SessionController(provider);
  await controller.initialize();
  assert.equal(controller.getSnapshot().status, "authenticated");
  assert.equal(controller.getSnapshot().notice?.kind, "expiring");
  controller.expire("The server rejected the expired session.");
  assert.equal(controller.getSnapshot().status, "expired");
  assert.equal(controller.getSnapshot().error?.code, "session-expired");
  controller.dispose();
});

test("login delegates to the provider and maps an unavailable provider without granting a session", async () => {
  const unavailable = new UnavailableAuthenticationProvider();
  const controller = new SessionController(unavailable);
  await controller.login({ returnTo: "/workspace" });
  assert.equal(controller.getSnapshot().status, "unavailable");
  assert.equal(controller.getSnapshot().session, null);
  assert.equal(controller.getSnapshot().error?.code, "not-configured");
  controller.dispose();
});

test("successful provider login installs only the returned session", async () => {
  const provider = new FakeProvider();
  const controller = new SessionController(provider);
  await controller.login({ returnTo: "/workspace" });
  assert.equal(controller.getSnapshot().status, "authenticated");
  assert.equal(controller.getSnapshot().session?.sessionId, "session-ref-test");
  controller.dispose();
});

test("login exposes a signing-in state, then installs the provider-verified identity", async () => {
  const provider = new FakeProvider();
  let finishLogin!: (session: AuthSession) => void;
  provider.beginLogin = () =>
    new Promise((resolve) => {
      finishLogin = resolve;
    });
  const controller = new SessionController(provider);
  const observed: string[] = [];
  controller.subscribe(() => observed.push(controller.getSnapshot().status));
  const pending = controller.login({ returnTo: "/dashboard" });
  assert.equal(controller.getSnapshot().status, "signing-in");
  assert.equal(controller.getSnapshot().session, null);
  finishLogin(makeSession());
  await pending;
  assert.equal(controller.getSnapshot().status, "authenticated");
  assert.ok(observed.includes("signing-in"));
  controller.dispose();
});

test("login errors distinguish invalid credentials, denied access and unavailable providers", async () => {
  const invalid = new FakeProvider();
  invalid.loginError = new AuthenticationError(
    "invalid-credentials",
    "The identity provider could not verify this session.",
  );
  const invalidController = new SessionController(invalid);
  await invalidController.login({ returnTo: "/dashboard" });
  assert.equal(invalidController.getSnapshot().status, "unauthenticated");
  assert.equal(
    invalidController.getSnapshot().error?.code,
    "invalid-credentials",
  );
  invalidController.dispose();

  const denied = new FakeProvider();
  denied.loginError = new AuthenticationError(
    "access-denied",
    "Access denied by the identity provider.",
  );
  const deniedController = new SessionController(denied);
  await deniedController.login({ returnTo: "/dashboard" });
  assert.equal(deniedController.getSnapshot().status, "denied");
  assert.equal(deniedController.getSnapshot().session, null);
  deniedController.dispose();

  const unavailable = new FakeProvider();
  unavailable.loginError = new AuthenticationError(
    "service-unavailable",
    "Identity service unavailable.",
  );
  const unavailableController = new SessionController(unavailable);
  await unavailableController.login({ returnTo: "/dashboard" });
  assert.equal(unavailableController.getSnapshot().status, "unavailable");
  assert.equal(unavailableController.getSnapshot().session, null);
  unavailableController.dispose();
});

test("logout revokes through the provider and clears the displayed session", async () => {
  const provider = new FakeProvider();
  const controller = new SessionController(provider);
  await controller.initialize();
  await controller.logout();
  assert.equal(provider.logoutCalls, 1);
  assert.equal(controller.getSnapshot().status, "unauthenticated");
  assert.equal(controller.getSnapshot().session, null);
  controller.dispose();
});

test("failed logout clears local identity but reports that revocation was not confirmed", async () => {
  const provider = new FakeProvider();
  provider.logoutError = new AuthenticationError(
    "service-unavailable",
    "Sign-out could not be confirmed.",
  );
  const controller = new SessionController(provider);
  await controller.initialize();
  await assert.rejects(controller.logout(), /Sign-out could not be confirmed/);
  assert.equal(controller.getSnapshot().status, "unavailable");
  assert.equal(controller.getSnapshot().session, null);
  assert.equal(controller.getSnapshot().error?.code, "service-unavailable");
  controller.dispose();
});

test("cookie session adapter maps expired and denied HTTP responses to distinct session outcomes", async () => {
  const expiredProvider = new CookieSessionAuthenticationProvider(
    {
      session: "/auth/session",
      loginStart: "/auth/login",
      logout: "/auth/logout",
      organization: "/auth/organization",
    },
    {
      fetcher: async () =>
        Response.json({ error: { code: "session_expired" } }, { status: 401 }),
    },
  );
  await assert.rejects(
    expiredProvider.readSession(),
    (error: unknown) =>
      error instanceof AuthenticationError && error.code === "session-expired",
  );

  const deniedProvider = new CookieSessionAuthenticationProvider(
    {
      session: "/auth/session",
      loginStart: "/auth/login",
      logout: "/auth/logout",
      organization: "/auth/organization",
    },
    {
      fetcher: async () =>
        Response.json({ error: { code: "forbidden" } }, { status: 403 }),
    },
  );
  await assert.rejects(
    deniedProvider.readSession(),
    (error: unknown) =>
      error instanceof AuthenticationError && error.code === "access-denied",
  );
});

test("protected API 401 and 403 responses notify the session controller without reading credentials", async () => {
  const statuses: number[] = [];
  const listener = (event: Event) =>
    statuses.push((event as CustomEvent<{ status: number }>).detail.status);
  window.addEventListener("sentinel:auth-response", listener);
  setAuthenticatedRequestScope(true);
  try {
    await authenticatedFetch(
      "/api/v1/events",
      {},
      async () => new Response(null, { status: 401 }),
    );
    await authenticatedFetch(
      "/api/v1/events",
      {},
      async () => new Response(null, { status: 403 }),
    );
  } finally {
    setAuthenticatedRequestScope(false);
    window.removeEventListener("sentinel:auth-response", listener);
  }
  assert.deepEqual(statuses, [401, 403]);
});

test("protected transport requires a server scope and never forwards bearer credentials or follows redirects", async () => {
  let calls = 0;
  const fetcher: typeof fetch = async (_target, init) => {
    calls++;
    assert.equal(init?.credentials, "same-origin");
    assert.equal(init?.mode, "same-origin");
    assert.equal(init?.redirect, "error");
    assert.equal(init?.cache, "no-store");
    assert.equal(
      new Headers(init?.headers).get("Content-Type"),
      "application/json",
    );
    return new Response(null, { status: 204 });
  };
  setAuthenticatedRequestScope(false);
  await assert.rejects(
    authenticatedFetch("/api/v1/events", {}, fetcher),
    /verified server session/,
  );
  setAuthenticatedRequestScope(true);
  try {
    await assert.rejects(
      authenticatedFetch("https://other.example.invalid/api", {}, fetcher),
      /same-origin/,
    );
    await assert.rejects(
      authenticatedFetch(
        "/api/v1/events",
        { headers: { Authorization: "synthetic" } },
        fetcher,
      ),
      /session cookie/,
    );
    await assert.rejects(
      authenticatedFetch(
        "/api/v1/events",
        { method: "POST", headers: { "Content-Type": "text/plain" } },
        fetcher,
      ),
      /JSON/,
    );
    await authenticatedFetch("/api/v1/events", { method: "POST" }, fetcher);
    assert.equal(calls, 1);
  } finally {
    setAuthenticatedRequestScope(false);
  }
});

test("a late response cannot expire a new session after the active scope changes", async () => {
  let reply!: (response: Response) => void;
  const statuses: number[] = [];
  const listener = (event: Event) =>
    statuses.push((event as CustomEvent<{ status: number }>).detail.status);
  window.addEventListener("sentinel:auth-response", listener);
  setAuthenticatedRequestScope(true);
  try {
    const stale = authenticatedFetch(
      "/api/v1/events",
      {},
      async () =>
        new Promise((resolve) => {
          reply = resolve;
        }),
    );
    setAuthenticatedRequestScope(true);
    reply(new Response(null, { status: 401 }));
    await assert.rejects(stale, { name: "AbortError" });
    assert.deepEqual(statuses, []);
  } finally {
    setAuthenticatedRequestScope(false);
    window.removeEventListener("sentinel:auth-response", listener);
  }
});

test("an unresolved organization change suspends protected scope and does not restore stale identity on failure", async () => {
  const provider = new FakeProvider();
  const controller = new SessionController(provider);
  let rejectSwitch!: (error: Error) => void;
  provider.selectOrganization = () =>
    new Promise((_resolve, reject) => {
      rejectSwitch = reject;
    });
  await controller.initialize();
  assert.ok(authenticatedScope(controller.getSnapshot()));
  const change = controller.selectOrganization("org-two");
  assert.equal(authenticatedScope(controller.getSnapshot()), null);
  assert.equal(controller.getSnapshot().session, null);
  rejectSwitch(new Error("synthetic transport error"));
  await assert.rejects(change);
  assert.equal(controller.getSnapshot().status, "unavailable");
  assert.equal(authenticatedScope(controller.getSnapshot()), null);
  controller.dispose();
});

test("redirects use exact approved origins and display helpers keep synthetic private text out of exports", () => {
  const origin = "https://workspace.example.invalid";
  const idp = "https://identity.example.invalid";
  assert.equal(
    trustedLoginDestination(`${idp}/sso?state=synthetic`, origin, [idp], false)
      .origin,
    idp,
  );
  assert.throws(
    () =>
      trustedLoginDestination(
        "https://other.example.invalid/sso",
        origin,
        [idp],
        false,
      ),
    /unapproved/,
  );
  assert.throws(
    () =>
      trustedLoginDestination(
        "https://test-user@identity.example.invalid/sso",
        origin,
        [idp],
        false,
      ),
    /unapproved/,
  );
  assert.equal(safeReturnPath("/%2fother.example.invalid"), "/workspace");
  assert.equal(safeReturnPath("/\t/other.example.invalid"), "/workspace");
  assert.equal(maskedEmail("synthetic@example.invalid"), "•••@•••");
  assert.equal(spreadsheetCell("=1+1"), '"\'=1+1"');
  assert.equal(spreadsheetCell(-2), '"-2"');
  assert.equal(spreadsheetCell('review "label"'), '"review ""label"""');
});

test("denied access remains distinct from an unauthenticated state", () => {
  const controller = new SessionController(new FakeProvider());
  controller.deny("Server authorization denied the request.");
  assert.equal(controller.getSnapshot().status, "denied");
  assert.equal(controller.getSnapshot().error?.code, "access-denied");
  assert.equal(controller.getSnapshot().session, null);
  controller.dispose();
});

test("unavailable session service fails closed during initialization", async () => {
  const provider = new FakeProvider();
  provider.readError = new AuthenticationError(
    "service-unavailable",
    "Auth service offline.",
  );
  const controller = new SessionController(provider);
  await controller.initialize();
  assert.equal(controller.getSnapshot().status, "unavailable");
  assert.equal(controller.getSnapshot().session, null);
  controller.dispose();
});

test("organization changes are accepted only from the provider response", async () => {
  const provider = new FakeProvider();
  const controller = new SessionController(provider);
  await controller.initialize();
  await controller.selectOrganization("org-two");
  assert.equal(provider.selectedOrganization, "org-two");
  assert.equal(
    controller.getSnapshot().session?.activeOrganizationId,
    "org-two",
  );
  controller.dispose();
});

test("expired organization-change responses expire the session instead of retaining its old scope", async () => {
  const provider = new FakeProvider();
  provider.organizationError = new AuthenticationError(
    "session-expired",
    "Your session has expired.",
  );
  const controller = new SessionController(provider);
  await controller.initialize();
  await assert.rejects(
    controller.selectOrganization("org-two"),
    /session has expired/i,
  );
  assert.equal(controller.getSnapshot().status, "expired");
  assert.equal(controller.getSnapshot().session, null);
  assert.equal(controller.getSnapshot().notice?.kind, "expired");
  controller.dispose();
});

test("development mock is visibly synthetic, has no permissions, and cannot produce bearer credentials", async () => {
  const provider = new DevelopmentMockAuthenticationProvider();
  const session = await provider.beginLogin({ returnTo: "/workspace" });
  assert.equal(session.source, "development-mock");
  assert.equal(
    session.organizations[0]?.displayName,
    "Sentinel Preview (mock)",
  );
  assert.deepEqual(session.permissions, []);
  assert.equal("token" in session, false);
  assert.equal(provider.mode, "development-mock");
});

test("development mock requires both a development build and explicit opt-in", () => {
  assert.equal(isDevelopmentMockEnabled("development", "true"), true);
  assert.equal(isDevelopmentMockEnabled("production", "true"), false);
  assert.equal(isDevelopmentMockEnabled("test", "true"), false);
  assert.equal(isDevelopmentMockEnabled("development", "false"), false);
});

test("cookie adapter uses same-origin credentials and normalizes an integration response", async () => {
  let receivedCredentials: RequestCredentials | undefined;
  const provider = new CookieSessionAuthenticationProvider(
    {
      session: "/auth/session",
      loginStart: "/auth/login",
      logout: "/auth/logout",
      organization: "/auth/organization",
    },
    {
      fetcher: async (_input, init) => {
        receivedCredentials = init?.credentials;
        return Response.json({
          session_id: "session-42",
          authenticated_at: new Date().toISOString(),
          expires_at: new Date(Date.now() + 60_000).toISOString(),
          user: { subject_id: "subject-42", display_name: "Verified User" },
          organizations: [
            { organization_id: "org-42", display_name: "Verified Org" },
          ],
          active_organization_id: "org-42",
          roles: ["AUDITOR"],
          permissions: ["audit.read"],
        });
      },
    },
  );
  const session = await provider.readSession();
  assert.equal(receivedCredentials, "same-origin");
  assert.equal(session?.source, "server");
  assert.equal(session?.activeOrganizationId, "org-42");
  assert.equal("token" in (session ?? {}), false);
});

test("cookie adapter rejects cross-origin endpoint configuration and unsafe return targets", () => {
  assert.throws(
    () =>
      new CookieSessionAuthenticationProvider({
        session: "https://identity.example/session",
        loginStart: "/auth/login",
        logout: "/auth/logout",
        organization: "/auth/organization",
      }),
    AuthenticationError,
  );
  assert.equal(safeReturnPath("//attacker.invalid"), "/workspace");
  assert.equal(safeReturnPath("\\\\attacker.invalid"), "/workspace");
  assert.equal(
    safeReturnPath("/workspace?tab=identity"),
    "/workspace?tab=identity",
  );
});

const cookieRoutes = {
  session: "/auth/session",
  loginStart: "/auth/login",
  logout: "/auth/logout",
  organization: "/auth/organization",
};

test("cookie login validates before sending and treats the IdP response as untrusted", async () => {
  const requests: { path: string; init?: RequestInit }[] = [];
  const provider = new CookieSessionAuthenticationProvider(cookieRoutes, {
    fetcher: async (path, init) => {
      requests.push({ path: String(path), init });
      return Response.json({
        redirect_url: "https://unconfigured.example.invalid/sso",
      });
    },
  });
  await assert.rejects(
    provider.beginLogin({ returnTo: "/workspace", loginHint: "invalid-email" }),
    { code: "invalid-credentials" },
  );
  assert.equal(requests.length, 0);
  await assert.rejects(
    provider.beginLogin({
      returnTo: "//unconfigured.example.invalid",
      loginHint: "fixture@example.invalid",
    }),
    { code: "invalid-response" },
  );
  assert.equal(requests[0]?.path, cookieRoutes.loginStart);
  assert.equal(requests[0]?.init?.redirect, "error");
  assert.equal(requests[0]?.init?.method, "POST");
  assert.deepEqual(JSON.parse(String(requests[0]?.init?.body)), {
    return_to: "/workspace",
    login_hint: "fixture@example.invalid",
  });
});

test("cookie session rejects invalid payloads and makes repeated logout safe", async () => {
  let next = new Response("bad JSON", { status: 200 });
  const requests: RequestInit[] = [];
  const provider = new CookieSessionAuthenticationProvider(cookieRoutes, {
    fetcher: async (_path, init) => {
      requests.push(init ?? {});
      return next;
    },
  });
  await assert.rejects(provider.readSession(), { code: "invalid-response" });
  next = Response.json({ error: { code: "session_missing" } }, { status: 401 });
  assert.equal(await provider.readSession(), null);
  await provider.logout();
  assert.equal(requests.at(-1)?.method, "POST");
  assert.equal(
    new Headers(requests.at(-1)?.headers).get("Content-Type"),
    "application/json",
  );
  next = Response.json(
    { message: "untrusted synthetic outage detail" },
    { status: 503 },
  );
  await assert.rejects(provider.logout(), {
    code: "service-unavailable",
    message: "The authentication service is temporarily unavailable.",
  });
});

test("cookie organization selection rejects mismatched schemas and forwards only the selected organization", async () => {
  let submitted: unknown;
  const provider = new CookieSessionAuthenticationProvider(cookieRoutes, {
    fetcher: async (_path, init) => {
      submitted = JSON.parse(String(init?.body));
      return Response.json({ data: { organizations: [] } });
    },
  });
  await assert.rejects(provider.selectOrganization("synthetic-organization"), {
    code: "invalid-response",
  });
  assert.deepEqual(submitted, { organization_id: "synthetic-organization" });
});
