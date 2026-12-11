import {
  AuthenticationError,
  type AuthErrorState,
  type AuthSession,
  type AuthState,
  type AuthenticationProvider,
  type LoginRequest,
} from "../../types/auth";

const INITIAL_STATE: AuthState = {
  status: "initializing",
  session: null,
  error: null,
  notice: null,
};

export function authenticatedScope(state: AuthState): string | null {
  const session = state.status === "authenticated" ? state.session : null;
  return session?.source === "server"
    ? JSON.stringify([
        session.user.subjectId,
        session.sessionId,
        session.activeOrganizationId,
      ])
    : null;
}

function errorState(error: unknown): AuthErrorState {
  if (error instanceof AuthenticationError) {
    return { code: error.code, message: error.message };
  }
  return {
    code: "unknown",
    message: "The authentication request could not be completed.",
  };
}

export class SessionController {
  private state: AuthState = INITIAL_STATE;
  private readonly listeners = new Set<() => void>();
  private readonly provider: AuthenticationProvider;
  private expiryTimer: ReturnType<typeof setTimeout> | null = null;
  private warningTimer: ReturnType<typeof setTimeout> | null = null;
  private operationId = 0;

  constructor(provider: AuthenticationProvider) {
    this.provider = provider;
  }

  getSnapshot = (): AuthState => this.state;
  getServerSnapshot = (): AuthState => INITIAL_STATE;

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  private setState(next: AuthState): void {
    this.state = next;
    for (const listener of this.listeners) listener();
  }

  private clearTimers(): void {
    if (this.expiryTimer) clearTimeout(this.expiryTimer);
    if (this.warningTimer) clearTimeout(this.warningTimer);
    this.expiryTimer = null;
    this.warningTimer = null;
  }

  private applySession(session: AuthSession): void {
    this.clearTimers();
    const remaining = Date.parse(session.expiresAt) - Date.now();
    if (!Number.isFinite(remaining) || remaining <= 0) {
      this.setState({
        status: "expired",
        session: null,
        error: {
          code: "session-expired",
          message: "Your session has expired. Sign in again to continue.",
        },
        notice: {
          kind: "expired",
          message: "Your session has expired. Sign in again to continue.",
        },
      });
      return;
    }

    this.setState({
      status: "authenticated",
      session,
      error: null,
      notice: null,
    });
    const warnAfter = remaining - 60_000;
    if (warnAfter <= 0) {
      this.setState({
        status: "authenticated",
        session,
        error: null,
        notice: {
          kind: "expiring",
          message:
            "Your session is nearing expiration. Save your work and sign in again if needed.",
        },
      });
    } else {
      this.warningTimer = setTimeout(
        () => {
          if (
            this.state.status === "authenticated" &&
            this.state.session?.sessionId === session.sessionId
          ) {
            this.setState({
              ...this.state,
              notice: {
                kind: "expiring",
                message:
                  "Your session is nearing expiration. Save your work and sign in again if needed.",
              },
            });
          }
        },
        Math.min(warnAfter, 2_147_000_000),
      );
    }
    this.expiryTimer = setTimeout(
      () => this.expire(),
      Math.min(remaining, 2_147_000_000),
    );
  }

  async initialize(): Promise<void> {
    const operationId = ++this.operationId;
    this.clearTimers();
    this.setState({
      status: "initializing",
      session: null,
      error: null,
      notice: null,
    });
    try {
      const session = await this.provider.readSession();
      if (operationId !== this.operationId) return;
      if (!session) {
        this.setState({
          status: "unauthenticated",
          session: null,
          error: null,
          notice: null,
        });
        return;
      }
      this.applySession(session);
    } catch (error) {
      if (operationId !== this.operationId) return;
      const mapped = errorState(error);
      const status =
        mapped.code === "access-denied"
          ? "denied"
          : mapped.code === "session-expired"
            ? "expired"
            : "unavailable";
      this.setState({
        status,
        session: null,
        error: mapped,
        notice:
          status === "expired"
            ? { kind: "expired", message: mapped.message }
            : null,
      });
    }
  }

  async login(request: LoginRequest): Promise<void> {
    const operationId = ++this.operationId;
    this.clearTimers();
    this.setState({
      status: "signing-in",
      session: null,
      error: null,
      notice: null,
    });
    try {
      const session = await this.provider.beginLogin(request);
      if (operationId !== this.operationId) return;
      if (session) this.applySession(session);
    } catch (error) {
      if (operationId !== this.operationId) return;
      const mapped = errorState(error);
      this.setState({
        status:
          mapped.code === "access-denied"
            ? "denied"
            : mapped.code === "session-expired"
              ? "expired"
              : [
                    "not-configured",
                    "service-unavailable",
                    "invalid-response",
                    "unknown",
                  ].includes(mapped.code)
                ? "unavailable"
                : "unauthenticated",
        session: null,
        error: mapped,
        notice:
          mapped.code === "session-expired"
            ? { kind: "expired", message: mapped.message }
            : null,
      });
    }
  }

  async logout(): Promise<void> {
    const operationId = ++this.operationId;
    this.clearTimers();
    this.setState({
      status: "signing-out",
      session: null,
      error: null,
      notice: null,
    });
    try {
      await this.provider.logout();
      if (operationId !== this.operationId) return;
      this.setState({
        status: "unauthenticated",
        session: null,
        error: null,
        notice: null,
      });
    } catch (error) {
      if (operationId !== this.operationId) return;
      const mapped = errorState(error);
      this.setState({
        status: "unavailable",
        session: null,
        error: mapped,
        notice: null,
        logoutUnconfirmed: true,
      });
      throw new AuthenticationError(mapped.code, mapped.message);
    }
  }

  async selectOrganization(organizationId: string): Promise<void> {
    if (this.state.status !== "authenticated" || !this.state.session) return;
    const operationId = ++this.operationId;
    const session = this.state.session;
    if (
      !session.organizations.some(
        (organization) => organization.organizationId === organizationId,
      )
    ) {
      this.deny();
      throw new AuthenticationError(
        "access-denied",
        "The selected organization is not available in the verified session.",
      );
    }
    this.clearTimers();
    this.setState({
      status: "initializing",
      session: null,
      error: null,
      notice: null,
    });
    try {
      const verifiedSession =
        await this.provider.selectOrganization(organizationId);
      if (operationId !== this.operationId) return;
      if (
        verifiedSession.activeOrganizationId !== organizationId ||
        verifiedSession.user.subjectId !== session.user.subjectId ||
        verifiedSession.source !== session.source
      ) {
        throw new AuthenticationError(
          "invalid-response",
          "The session service did not confirm the requested organization.",
        );
      }
      this.applySession(verifiedSession);
    } catch (error) {
      if (operationId !== this.operationId) return;
      const mapped = errorState(error);
      if (mapped.code === "access-denied") {
        this.deny(mapped.message);
      } else if (mapped.code === "session-expired") {
        this.expire(mapped.message);
      } else {
        // A failed response cannot establish whether the server committed the switch.
        this.setState({
          status: "unavailable",
          session: null,
          error: mapped,
          notice: null,
        });
      }
      throw new AuthenticationError(mapped.code, mapped.message);
    }
  }

  expire(
    message = "Your session has expired. Sign in again to continue.",
  ): void {
    this.operationId += 1;
    this.clearTimers();
    this.setState({
      status: "expired",
      session: null,
      error: { code: "session-expired", message },
      notice: { kind: "expired", message },
    });
  }

  deny(
    message = "Your identity does not have access to this workspace.",
  ): void {
    this.operationId += 1;
    this.clearTimers();
    this.setState({
      status: "denied",
      session: null,
      error: { code: "access-denied", message },
      notice: null,
    });
  }

  dismissNotice(): void {
    if (this.state.notice) this.setState({ ...this.state, notice: null });
  }

  dispose(): void {
    this.operationId += 1;
    this.clearTimers();
    this.listeners.clear();
  }
}
