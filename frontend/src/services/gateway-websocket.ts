import { DashboardFrameSchema, type DashboardFrame } from "@/lib/api/schemas";

export type LiveConnectionState =
  | "idle"
  | "connecting"
  | "connected"
  | "reconnecting"
  | "unavailable"
  | "denied"
  | "closed";

export interface WebSocketAuthorizationAdapter {
  /** Returns a trusted same-origin proxy URL. Implementations must never place credentials in the URL. */
  connectionUrl(): Promise<URL>;
}

export class SameOriginCookieProxyAdapter implements WebSocketAuthorizationAdapter {
  constructor(private readonly path = process.env.NEXT_PUBLIC_EVENTS_WS_PATH) {}

  async connectionUrl(): Promise<URL> {
    if (!this.path || typeof window === "undefined")
      throw new Error(
        "A trusted same-origin event WebSocket proxy is not configured.",
      );
    if (
      !this.path.startsWith("/") ||
      this.path.startsWith("//") ||
      /[?#\\]/.test(this.path)
    )
      throw new Error(
        "The event WebSocket proxy path must be a same-origin path without query parameters.",
      );
    const url = new URL(this.path, window.location.origin);
    if (url.origin !== window.location.origin)
      throw new Error("Cross-origin WebSocket credentials are unsupported.");
    url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
    return url;
  }
}

export type EventListener = (frame: DashboardFrame) => void;
const INVALID_FRAME_CLOSE = 4002;

export function isSameOriginSocket(url: URL, origin: string): boolean {
  const expected = new URL(origin);
  expected.protocol = expected.protocol === "https:" ? "wss:" : "ws:";
  return (
    url.origin === expected.origin &&
    !url.search &&
    !url.hash &&
    !url.username &&
    !url.password
  );
}

/** Browser WebSocket client. Session cookies are sent by the browser to the same-origin proxy. */
export class GatewayEventsClient {
  private socket: WebSocket | null = null;
  private retryTimer: ReturnType<typeof setTimeout> | undefined;
  private handshakeTimer: ReturnType<typeof setTimeout> | undefined;
  private stableTimer: ReturnType<typeof setTimeout> | undefined;
  private attempts = 0;
  private stopped = false;
  private connecting = false;
  private state: LiveConnectionState = "idle";
  private readonly listeners = new Set<EventListener>();
  private readonly stateListeners = new Set<
    (state: LiveConnectionState) => void
  >();

  constructor(
    private readonly adapter: WebSocketAuthorizationAdapter,
    private readonly maxAttempts = 5,
  ) {}

  getState() {
    return this.state;
  }
  subscribe(listener: EventListener) {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }
  subscribeState(listener: (state: LiveConnectionState) => void) {
    this.stateListeners.add(listener);
    listener(this.state);
    return () => this.stateListeners.delete(listener);
  }

  async connect() {
    if (this.socket || this.stopped || this.connecting || this.retryTimer)
      return;
    this.connecting = true;
    this.setState(this.attempts ? "reconnecting" : "connecting");
    try {
      const url = await this.adapter.connectionUrl();
      if (this.stopped) return;
      if (
        typeof window === "undefined" ||
        !isSameOriginSocket(url, window.location.origin)
      ) {
        throw new Error(
          "Expected a same-origin event URL without query or user information.",
        );
      }
      this.socket = new WebSocket(url);
      this.handshakeTimer = setTimeout(
        () => this.socket?.close(4000, "handshake timeout"),
        7000,
      );
      this.socket.onmessage = (event) => {
        let value: unknown;
        if (
          this.stopped ||
          typeof event.data !== "string" ||
          event.data.length > 8192
        ) {
          this.socket?.close(INVALID_FRAME_CLOSE, "invalid frame");
          return;
        }
        try {
          value = JSON.parse(event.data);
        } catch {
          this.socket?.close(INVALID_FRAME_CLOSE, "invalid frame");
          return;
        }
        const parsed = DashboardFrameSchema.safeParse(value);
        if (!parsed.success) {
          this.socket?.close(INVALID_FRAME_CLOSE, "contract mismatch");
          return;
        }
        if (
          parsed.data.type === "dashboard.connected" &&
          this.state !== "connected"
        ) {
          clearTimeout(this.handshakeTimer);
          this.handshakeTimer = undefined;
          this.setState("connected");
          this.stableTimer = setTimeout(() => {
            this.attempts = 0;
            this.stableTimer = undefined;
          }, 30_000);
        } else if (
          this.state !== "connected" ||
          parsed.data.type === "dashboard.connected"
        ) {
          this.socket?.close(INVALID_FRAME_CLOSE, "invalid frame order");
          return;
        }
        for (const listener of this.listeners) listener(parsed.data);
      };
      this.socket.onerror = () => {
        /* close event owns lifecycle/retry decisions */
      };
      this.socket.onclose = (event) => {
        if (this.stableTimer) clearTimeout(this.stableTimer);
        clearTimeout(this.handshakeTimer);
        this.stableTimer = undefined;
        this.handshakeTimer = undefined;
        this.socket = null;
        if (this.stopped) {
          this.setState("closed");
          return;
        }
        if (event.code === 1008 || event.code === 4403 || event.code === 4401) {
          this.setState("denied");
          return;
        }
        if (event.code === 1002 || event.code === INVALID_FRAME_CLOSE) {
          this.setState("unavailable");
          return;
        }
        this.scheduleReconnect();
      };
    } catch {
      this.setState("unavailable");
    } finally {
      this.connecting = false;
    }
  }

  disconnect() {
    this.stopped = true;
    if (this.retryTimer) clearTimeout(this.retryTimer);
    if (this.stableTimer) clearTimeout(this.stableTimer);
    clearTimeout(this.handshakeTimer);
    this.socket?.close(1000, "client disconnected");
    this.socket = null;
    this.setState("closed");
  }

  private scheduleReconnect() {
    this.attempts += 1;
    if (this.attempts > this.maxAttempts) {
      this.setState("unavailable");
      return;
    }
    this.setState("reconnecting");
    this.retryTimer = setTimeout(
      () => {
        this.retryTimer = undefined;
        void this.connect();
      },
      Math.min(500 * 2 ** (this.attempts - 1), 10_000),
    );
  }

  private setState(state: LiveConnectionState) {
    this.state = state;
    for (const listener of this.stateListeners) listener(state);
  }
}
