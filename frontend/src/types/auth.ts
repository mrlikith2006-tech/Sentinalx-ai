export type SessionSource = "server" | "development-mock";

export interface AuthOrganization {
  organizationId: string;
  displayName: string;
}

export interface AuthUser {
  subjectId: string;
  displayName: string;
  email?: string;
}

/** Snapshot from a trusted session adapter. Roles/scopes are display claims only. */
export interface AuthSession {
  sessionId: string;
  authenticatedAt: string;
  expiresAt: string;
  user: AuthUser;
  organizations: AuthOrganization[];
  activeOrganizationId: string;
  roles: string[];
  permissions: string[];
  source: SessionSource;
}

export type SessionStatus =
  | "initializing"
  | "unauthenticated"
  | "signing-in"
  | "authenticated"
  | "signing-out"
  | "expired"
  | "denied"
  | "unavailable";

export type AuthErrorCode =
  | "not-configured"
  | "invalid-credentials"
  | "access-denied"
  | "session-expired"
  | "service-unavailable"
  | "invalid-response"
  | "unknown";

export interface AuthErrorState {
  code: AuthErrorCode;
  message: string;
}

export interface SessionNotice {
  kind: "expiring" | "expired";
  message: string;
}

export interface AuthState {
  status: SessionStatus;
  session: AuthSession | null;
  error: AuthErrorState | null;
  notice: SessionNotice | null;
  logoutUnconfirmed?: boolean;
}

export interface LoginRequest {
  returnTo: string;
  loginHint?: string;
}

export interface AuthenticationProvider {
  readonly mode: "cookie-session" | "development-mock" | "unavailable";
  readSession(): Promise<AuthSession | null>;
  beginLogin(request: LoginRequest): Promise<AuthSession | null>;
  logout(): Promise<void>;
  selectOrganization(organizationId: string): Promise<AuthSession>;
}

export class AuthenticationError extends Error {
  readonly code: AuthErrorCode;

  constructor(code: AuthErrorCode, message: string) {
    super(message);
    this.name = "AuthenticationError";
    this.code = code;
  }
}
