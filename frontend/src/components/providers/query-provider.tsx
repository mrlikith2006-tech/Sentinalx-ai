"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useEffect, useState, type ReactNode } from "react";
import { ApiError } from "@/lib/api/api-error";
import { apiConfig } from "@/lib/api/config";
import { useSession } from "@/hooks/use-session";
import { authenticatedScope } from "@/lib/auth/session-controller";

export function QueryProvider({ children }: { children: ReactNode }) {
  const { state } = useSession();
  return (
    <ScopedQueryProvider key={authenticatedScope(state) ?? "public"}>
      {children}
    </ScopedQueryProvider>
  );
}

function ScopedQueryProvider({ children }: { children: ReactNode }) {
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 30_000,
            gcTime: 5 * 60_000,
            refetchOnWindowFocus: true,
            retry: (failureCount, error) =>
              error instanceof ApiError &&
              error.method === "GET" &&
              error.retryable &&
              failureCount < apiConfig.maxReadRetries,
            retryDelay: (attempt) => Math.min(1_000 * 2 ** attempt, 5_000),
          },
          mutations: { retry: false },
        },
      }),
  );
  useEffect(
    () => () => {
      void client.cancelQueries();
      client.clear();
    },
    [client],
  );
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
