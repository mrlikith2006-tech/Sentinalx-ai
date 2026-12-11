"use client";

import {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import type { AuthenticationProvider, LoginRequest } from "@/types/auth";
import {
  authenticatedScope,
  SessionController,
} from "@/lib/auth/session-controller";
import { createAuthenticationProvider } from "@/services/authentication";
import { setAuthenticatedRequestScope } from "@/services/authenticated-fetch";
import { useAppStore } from "@/store/app-store";

interface SessionContextValue {
  state: ReturnType<SessionController["getSnapshot"]>;
  providerMode: AuthenticationProvider["mode"];
  login(request: LoginRequest): Promise<void>;
  logout(): Promise<void>;
  selectOrganization(organizationId: string): Promise<void>;
  dismissNotice(): void;
  refresh(): Promise<void>;
}

const SessionContext = createContext<SessionContextValue | null>(null);

export function SessionProvider({
  children,
  authenticationProvider,
}: {
  children: ReactNode;
  authenticationProvider?: AuthenticationProvider;
}) {
  const [runtime] = useState(() => {
    const provider = authenticationProvider ?? createAuthenticationProvider();
    return { provider, controller: new SessionController(provider) };
  });
  const { provider, controller } = runtime;
  const state = useSyncExternalStore(
    controller.subscribe,
    controller.getSnapshot,
    controller.getServerSnapshot,
  );

  useEffect(() => {
    let scope = authenticatedScope(controller.getSnapshot());
    setAuthenticatedRequestScope(Boolean(scope));
    const stop = controller.subscribe(() => {
      const next = authenticatedScope(controller.getSnapshot());
      if (scope === next) return;
      scope = next;
      setAuthenticatedRequestScope(Boolean(scope));
      useAppStore.getState().clearNotifications();
    });
    void controller.initialize();
    const onUnauthorized = (event: Event) => {
      if (!scope) return;
      const detail = (event as CustomEvent<{ status?: number }>).detail;
      if (detail?.status === 401) controller.expire();
      if (detail?.status === 403) controller.deny();
    };
    window.addEventListener("sentinel:auth-response", onUnauthorized);
    return () => {
      window.removeEventListener("sentinel:auth-response", onUnauthorized);
      stop();
      setAuthenticatedRequestScope(false);
      controller.dispose();
    };
  }, [controller]);

  const value = useMemo<SessionContextValue>(
    () => ({
      state,
      providerMode: provider.mode,
      login: (request) => controller.login(request),
      logout: () => controller.logout(),
      selectOrganization: (organizationId) =>
        controller.selectOrganization(organizationId),
      dismissNotice: () => controller.dismissNotice(),
      refresh: () => controller.initialize(),
    }),
    [controller, provider.mode, state],
  );

  return (
    <SessionContext.Provider value={value}>{children}</SessionContext.Provider>
  );
}

export function useSession() {
  const context = useContext(SessionContext);
  if (!context)
    throw new Error("useSession must be used within SessionProvider.");
  return context;
}
