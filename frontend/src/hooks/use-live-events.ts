"use client";

import {
  createContext,
  createElement,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useSession } from "@/hooks/use-session";
import {
  GatewayEventsClient,
  SameOriginCookieProxyAdapter,
  type LiveConnectionState,
} from "@/services/gateway-websocket";
import {
  notificationForFrame,
  notificationScope,
  type LiveEventFrame,
} from "@/lib/notification-events";
import { useAppStore } from "@/store/app-store";
import { authenticatedRequestSignal } from "@/services/authenticated-fetch";

const LIVE_EVENT_BUFFER_LIMIT = 200;
const DEDUP_LIMIT = 1000;
const emptyEvents: LiveEventFrame[] = [];

const EventsContext = createContext(emptyEvents);
const ConnectionContext = createContext({
  connection: "idle" as LiveConnectionState,
  available: false,
  staleDataMayRemain: true,
  reconnect: () => {},
});

const refreshRoutes: Partial<Record<LiveEventFrame["category"], string[]>> = {
  agent: ["agents", "sessions"],
  security: ["security-assessments"],
  risk: ["risk-assessments"],
  approval: ["approvals", "audit-center"],
  authorization: ["audit", "audit-center"],
  research: ["experiments", "benchmarks"],
  privacy: ["risk-assessments"],
};

export function LiveEventsProvider({ children }: { children: ReactNode }) {
  const { state } = useSession();
  const queryClient = useQueryClient();
  const session =
    state.status === "authenticated" && state.session?.source === "server"
      ? state.session
      : null;
  const scope = session ? notificationScope(session) : null;
  const organization = session?.activeOrganizationId;
  const [snapshot, setSnapshot] = useState<{
    scope: string | null;
    connection: LiveConnectionState;
    events: LiveEventFrame[];
  }>({
    scope: null,
    connection: "idle",
    events: emptyEvents,
  });
  const [attempt, reconnect] = useState(0);
  const seen = useRef<{ scope: string | null; ids: Set<string> }>({
    scope: null,
    ids: new Set(),
  });

  useEffect(() => {
    if (seen.current.scope !== scope) {
      seen.current = { scope, ids: new Set() };
      useAppStore.getState().clearNotifications();
    }
    if (!scope || !organization) {
      setSnapshot({ scope: null, connection: "idle", events: emptyEvents });
      return;
    }
    const ids = seen.current.ids;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let publishTimer: ReturnType<typeof setTimeout> | undefined;
    const buffered: LiveEventFrame[] = [];
    const pending = new Set<string>();
    const requestScope = authenticatedRequestSignal();
    const refresh = (services: string[]) => {
      services.forEach((service) => pending.add(service));
      if (timer || requestScope.aborted) return;
      timer = setTimeout(() => {
        timer = undefined;
        const batch = new Set(pending);
        pending.clear();
        if (requestScope.aborted) return;
        void queryClient.invalidateQueries(
          {
            predicate: ({ queryKey }) =>
              queryKey[0] === "gateway" &&
              queryKey.includes(organization) &&
              (batch.has(String(queryKey[1])) ||
                (queryKey[1] === "audit-center" && batch.has("events"))),
          },
          { cancelRefetch: false },
        );
      }, 700);
    };
    const client = new GatewayEventsClient(new SameOriginCookieProxyAdapter());
    const stopScope = () => client.disconnect();
    requestScope.addEventListener("abort", stopScope, { once: true });
    const stopState = client.subscribeState((connection) =>
      setSnapshot((current) => ({
        scope,
        connection,
        events: current.scope === scope ? current.events : emptyEvents,
      })),
    );
    const stopEvents = client.subscribe((frame) => {
      if (requestScope.aborted) return;
      if (frame.type === "dashboard.connected") {
        refresh([
          "events",
          "risk-assessments",
          "security-assessments",
          "approvals",
          "agents",
          "experiments",
        ]);
        return;
      }
      if (
        frame.event.organization_id.toLowerCase() !== organization.toLowerCase()
      ) {
        buffered.length = 0;
        clearTimeout(publishTimer);
        clearTimeout(timer);
        client.disconnect();
        setSnapshot({ scope, connection: "denied", events: emptyEvents });
        return;
      }
      const id = frame.event.event_id.toLowerCase();
      if (ids.has(id)) return;
      ids.add(id);
      if (ids.size > DEDUP_LIMIT) {
        for (const oldest of ids) {
          ids.delete(oldest);
          break;
        }
      }
      buffered.push(frame);
      if (buffered.length > LIVE_EVENT_BUFFER_LIMIT) buffered.shift();
      publishTimer ??= setTimeout(() => {
        publishTimer = undefined;
        if (requestScope.aborted) return;
        const batch = buffered.splice(0);
        setSnapshot((current) => ({
          scope,
          connection: current.connection,
          events: [
            ...(current.scope === scope ? current.events : emptyEvents),
            ...batch,
          ].slice(-LIVE_EVENT_BUFFER_LIMIT),
        }));
        const notices = batch.flatMap(
          (item) => notificationForFrame(item, scope) ?? [],
        );
        useAppStore.getState().addNotifications(notices);
      }, 32);
      refresh(["events", ...(refreshRoutes[frame.category] ?? [])]);
    });
    void client.connect();
    return () => {
      clearTimeout(timer);
      clearTimeout(publishTimer);
      requestScope.removeEventListener("abort", stopScope);
      stopState();
      stopEvents();
      client.disconnect();
    };
  }, [attempt, scope, organization, queryClient]);

  const current = scope !== null && snapshot.scope === scope;
  const connection = current ? snapshot.connection : "idle";
  const status = useMemo(
    () => ({
      connection,
      available: connection === "connected",
      staleDataMayRemain: connection !== "connected",
      reconnect: () => {
        if (scope) reconnect((value) => value + 1);
      },
    }),
    [connection, scope],
  );
  return createElement(
    ConnectionContext.Provider,
    { value: status },
    createElement(
      EventsContext.Provider,
      { value: current ? snapshot.events : emptyEvents },
      children,
    ),
  );
}

export const useLiveConnection = () => useContext(ConnectionContext);
export const useLiveEvents = () => ({
  ...useLiveConnection(),
  events: useContext(EventsContext),
});
