import { z } from "zod";
import {
  AuthenticationError,
  type AuthOrganization,
  type AuthSession,
  type AuthenticationProvider,
  type LoginRequest,
} from "../types/auth";

export interface CookieAuthRoutes {
  session: string;
  loginStart: string;
  logout: string;
  organization: string;
}

export type SessionMapper = (payload: unknown) => AuthSession;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function stringValue(value: unknown, field: string): string {
  if (
    typeof value !== "string" ||
    value.trim().length === 0 ||
    value.length > 512
  ) {
    throw new AuthenticationError(
      "invalid-response",
      `Session response is missing ${field}.`,
    );
  }
  return value;
}

function stringList(value: unknown, field: string): string[] {
  if (
    !Array.isArray(value) ||
    value.length > 500 ||
    !value.every(
      (item) =>
        typeof item === "string" && item.length > 0 && item.length <= 256,
    )
  ) {
    throw new AuthenticationError(
      "invalid-response",
      `Session response has invalid ${field}.`,
    );
  }
  return value;
}

/**
 * Normalizes the proposed browser-safe session DTO. Deployments with a different
 * frozen contract should inject a mapper instead of changing the auth boundary.
 */
export function mapSessionSnapshot(payload: unknown): AuthSession {
  const root =
    isRecord(payload) && isRecord(payload.data) ? payload.data : payload;
  if (
    !isRecord(root) ||
    !isRecord(root.user) ||
    !Array.isArray(root.organizations) ||
    root.organizations.length > 500
  ) {
    throw new AuthenticationError(
      "invalid-response",
      "The session service returned an invalid response.",
    );
  }

  const user = root.user;
  const organizations: AuthOrganization[] = root.organizations.map((value) => {
    if (!isRecord(value)) {
      throw new AuthenticationError(
        "invalid-response",
        "The session service returned an invalid organization.",
      );
    }
    return {
      organizationId: stringValue(value.organization_id, "organization_id"),
      displayName: stringValue(value.display_name, "organization display name"),
    };
  });

  const session: AuthSession = {
    sessionId: stringValue(root.session_id, "session_id"),
    authenticatedAt: stringValue(root.authenticated_at, "authenticated_at"),
    expiresAt: stringValue(root.expires_at, "expires_at"),
    user: {
      subjectId: stringValue(user.subject_id, "user.subject_id"),
      displayName: stringValue(user.display_name, "user.display_name"),
      ...(typeof user.email === "string" && user.email.length <= 254
        ? { email: user.email }
        : {}),
    },
    organizations,
    activeOrganizationId: stringValue(
      root.active_organization_id,
      "active_organization_id",
    ),
    roles: stringList(root.roles, "roles"),
    permissions: stringList(root.permissions, "permissions"),
    source: "server",
  };

  if (
    !organizations.some(
      (item) => item.organizationId === session.activeOrganizationId,
    )
  ) {
    throw new AuthenticationError(
      "invalid-response",
      "The active organization is not in the verified session.",
    );
  }
  if (
    !Number.isFinite(Date.parse(session.expiresAt)) ||
    !Number.isFinite(Date.parse(session.authenticatedAt))
  ) {
    throw new AuthenticationError(
      "invalid-response",
      "The session service returned invalid timestamps.",
    );
  }
  return session;
}

function isSameOriginPath(value: string): boolean {
  const pathname = value.split(/[?#]/, 1)[0];
  return (
    value.length <= 2048 &&
    pathname.startsWith("/") &&
    !pathname.startsWith("//") &&
    !/[\\\u0000-\u0020\u007f]/u.test(value) &&
    !/%(?:0[0-9a-f]|1[0-9a-f]|2f|5c|7f|25)/i.test(pathname)
  );
}

function configuredPath(value: string, name: string): string {
  if (!isSameOriginPath(value) || /[?#]/.test(value)) {
    throw new AuthenticationError(
      "not-configured",
      `${name} must be a same-origin path.`,
    );
  }
  return value;
}

const requestDefaults = {
  mode: "same-origin",
  credentials: "same-origin",
  redirect: "error",
  cache: "no-store",
} as const;
const loginHint = z.string().max(254).email();

export function trustedLoginDestination(
  value: string,
  origin: string,
  trustedOrigins: readonly string[],
  development: boolean,
): URL {
  try {
    if (value.length > 4096 || /[\\\u0000-\u0020\u007f]/u.test(value))
      throw new Error();
    const destination = new URL(value, origin);
    const local = ["localhost", "127.0.0.1", "[::1]"].includes(
      destination.hostname,
    );
    const protocolAllowed =
      destination.protocol === "https:" ||
      (development && local && destination.protocol === "http:");
    if (
      protocolAllowed &&
      !destination.username &&
      !destination.password &&
      !destination.hash &&
      (destination.origin === origin ||
        trustedOrigins.includes(destination.origin))
    )
      return destination;
  } catch {
    /* Map URL parsing failures to the same safe error. */
  }
  throw new AuthenticationError(
    "invalid-response",
    "The identity provider returned an unapproved sign-in destination.",
  );
}

function responseError(status: number, code?: string): AuthenticationError {
  if (status === 401 && code === "session_expired") {
    return new AuthenticationError(
      "session-expired",
      "Your session has expired. Sign in again to continue.",
    );
  }
  if (status === 401) {
    return new AuthenticationError(
      "invalid-credentials",
      "The identity provider could not verify this session.",
    );
  }
  if (status === 403) {
    return new AuthenticationError(
      "access-denied",
      "Your identity does not have access to this workspace.",
    );
  }
  if (status === 404 || status === 501) {
    return new AuthenticationError(
      "not-configured",
      "Browser authentication is not available in this deployment.",
    );
  }
  if (status === 503 || status === 502 || status === 504) {
    return new AuthenticationError(
      "service-unavailable",
      "The authentication service is temporarily unavailable.",
    );
  }
  return new AuthenticationError(
    "unknown",
    "The authentication request could not be completed.",
  );
}

async function readErrorCode(response: Response): Promise<string | undefined> {
  try {
    const payload: unknown = await response.json();
    if (
      isRecord(payload) &&
      isRecord(payload.error) &&
      typeof payload.error.code === "string"
    ) {
      return payload.error.code;
    }
    if (isRecord(payload) && typeof payload.code === "string")
      return payload.code;
  } catch {
    // Error details are optional; stable HTTP status handling remains available.
  }
  return undefined;
}

async function requireSuccess(response: Response): Promise<void> {
  if (!response.ok) {
    throw responseError(response.status, await readErrorCode(response));
  }
}

export class CookieSessionAuthenticationProvider implements AuthenticationProvider {
  readonly mode = "cookie-session" as const;
  private readonly routes: CookieAuthRoutes;
  private readonly mapSession: SessionMapper;
  private readonly fetcher: typeof fetch;
  private readonly trustedOrigins: readonly string[];

  constructor(
    routes: CookieAuthRoutes,
    options: {
      mapSession?: SessionMapper;
      fetcher?: typeof fetch;
      trustedOrigins?: readonly string[];
    } = {},
  ) {
    this.routes = {
      session: configuredPath(routes.session, "Session path"),
      loginStart: configuredPath(routes.loginStart, "Login path"),
      logout: configuredPath(routes.logout, "Logout path"),
      organization: configuredPath(routes.organization, "Organization path"),
    };
    this.mapSession = options.mapSession ?? mapSessionSnapshot;
    this.fetcher = options.fetcher ?? ((input, init) => fetch(input, init));
    this.trustedOrigins = options.trustedOrigins ?? [];
  }

  async readSession(): Promise<AuthSession | null> {
    let response: Response;
    try {
      response = await this.fetcher(this.routes.session, {
        method: "GET",
        ...requestDefaults,
        signal: AbortSignal.timeout(10_000),
        headers: { Accept: "application/json" },
      });
    } catch {
      throw new AuthenticationError(
        "service-unavailable",
        "The authentication service could not be reached.",
      );
    }
    if (response.status === 401) {
      const code = await readErrorCode(response);
      if (code === "session_expired") throw responseError(401, code);
      return null;
    }
    await requireSuccess(response);
    try {
      return this.mapSession(await response.json());
    } catch (error) {
      if (error instanceof AuthenticationError) throw error;
      throw new AuthenticationError(
        "invalid-response",
        "The session service returned an invalid response.",
      );
    }
  }

  async beginLogin(request: LoginRequest): Promise<AuthSession | null> {
    if (request.loginHint && !loginHint.safeParse(request.loginHint).success) {
      throw new AuthenticationError(
        "invalid-credentials",
        "Enter a valid work email or leave the field blank.",
      );
    }
    let response: Response;
    try {
      response = await this.fetcher(this.routes.loginStart, {
        method: "POST",
        ...requestDefaults,
        signal: AbortSignal.timeout(15_000),
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          return_to: safeReturnPath(request.returnTo),
          ...(request.loginHint ? { login_hint: request.loginHint } : {}),
        }),
      });
    } catch {
      throw new AuthenticationError(
        "service-unavailable",
        "The identity provider could not be reached.",
      );
    }
    await requireSuccess(response);
    const payload: unknown = await response.json().catch(() => null);
    if (!isRecord(payload) || typeof payload.redirect_url !== "string") {
      throw new AuthenticationError(
        "invalid-response",
        "The identity provider returned an invalid sign-in response.",
      );
    }
    const destination = trustedLoginDestination(
      payload.redirect_url,
      window.location.origin,
      this.trustedOrigins,
      process.env.NODE_ENV === "development",
    );
    window.location.assign(destination.toString());
    return null;
  }

  async logout(): Promise<void> {
    let response: Response;
    try {
      response = await this.fetcher(this.routes.logout, {
        method: "POST",
        ...requestDefaults,
        signal: AbortSignal.timeout(15_000),
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json",
        },
      });
    } catch {
      throw new AuthenticationError(
        "service-unavailable",
        "The session service could not confirm sign-out.",
      );
    }
    if (response.status !== 401) await requireSuccess(response);
  }

  async selectOrganization(organizationId: string): Promise<AuthSession> {
    stringValue(organizationId, "organization_id");
    let response: Response;
    try {
      response = await this.fetcher(this.routes.organization, {
        method: "POST",
        ...requestDefaults,
        signal: AbortSignal.timeout(15_000),
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ organization_id: organizationId }),
      });
    } catch {
      throw new AuthenticationError(
        "service-unavailable",
        "Organization context could not be updated.",
      );
    }
    await requireSuccess(response);
    try {
      return this.mapSession(await response.json());
    } catch (error) {
      if (error instanceof AuthenticationError) throw error;
      throw new AuthenticationError(
        "invalid-response",
        "The session service returned an invalid response.",
      );
    }
  }
}

export class UnavailableAuthenticationProvider implements AuthenticationProvider {
  readonly mode = "unavailable" as const;

  async readSession(): Promise<null> {
    throw new AuthenticationError(
      "not-configured",
      "No browser-facing human authentication contract is configured.",
    );
  }

  async beginLogin(): Promise<null> {
    throw new AuthenticationError(
      "not-configured",
      "Sign-in is unavailable until a browser-facing identity provider is integrated.",
    );
  }

  async logout(): Promise<void> {
    throw new AuthenticationError(
      "not-configured",
      "The session service is not configured.",
    );
  }

  async selectOrganization(): Promise<AuthSession> {
    throw new AuthenticationError(
      "not-configured",
      "Organization selection is not configured.",
    );
  }
}

export class DevelopmentMockAuthenticationProvider implements AuthenticationProvider {
  readonly mode = "development-mock" as const;
  private current: AuthSession | null = null;

  async readSession(): Promise<AuthSession | null> {
    return this.current;
  }

  async beginLogin(_request: LoginRequest): Promise<AuthSession> {
    const now = new Date();
    const organizationId = "mock-org-sentinel-preview";
    this.current = {
      sessionId: "mock-session-local-only",
      authenticatedAt: now.toISOString(),
      expiresAt: new Date(now.getTime() + 30 * 60_000).toISOString(),
      user: {
        subjectId: "mock-user-local-only",
        displayName: "Development Preview Operator",
        email: "preview@example.invalid",
      },
      organizations: [
        { organizationId, displayName: "Sentinel Preview (mock)" },
      ],
      activeOrganizationId: organizationId,
      roles: ["DEVELOPMENT PREVIEW"],
      permissions: [],
      source: "development-mock",
    };
    return this.current;
  }

  async logout(): Promise<void> {
    this.current = null;
  }

  async selectOrganization(organizationId: string): Promise<AuthSession> {
    if (!this.current || this.current.activeOrganizationId !== organizationId) {
      throw new AuthenticationError(
        "access-denied",
        "The development preview has no other organizations.",
      );
    }
    return this.current;
  }
}

export function createAuthenticationProvider(): AuthenticationProvider {
  if (
    isDevelopmentMockEnabled(
      process.env.NODE_ENV,
      process.env.NEXT_PUBLIC_ENABLE_MOCK_AUTH,
    )
  ) {
    return new DevelopmentMockAuthenticationProvider();
  }

  const routes = {
    session: process.env.NEXT_PUBLIC_AUTH_SESSION_PATH ?? "",
    loginStart: process.env.NEXT_PUBLIC_AUTH_LOGIN_PATH ?? "",
    logout: process.env.NEXT_PUBLIC_AUTH_LOGOUT_PATH ?? "",
    organization: process.env.NEXT_PUBLIC_AUTH_ORGANIZATION_PATH ?? "",
  };
  if (Object.values(routes).every((value) => value.length > 0)) {
    try {
      const trustedOrigins = (process.env.NEXT_PUBLIC_AUTH_IDP_ORIGINS ?? "")
        .split(",")
        .map((value) => value.trim())
        .filter(Boolean);
      return new CookieSessionAuthenticationProvider(routes, {
        trustedOrigins,
      });
    } catch {
      return new UnavailableAuthenticationProvider();
    }
  }
  return new UnavailableAuthenticationProvider();
}

export function isDevelopmentMockEnabled(
  nodeEnvironment?: string,
  mockFlag?: string,
): boolean {
  return nodeEnvironment === "development" && mockFlag === "true";
}

export function safeReturnPath(path: string): string {
  if (!isSameOriginPath(path)) return "/workspace";
  return path;
}
