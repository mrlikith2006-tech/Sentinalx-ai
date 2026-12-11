"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";
import type { CollectionParams } from "@/types/api";
import { gatewayServices } from "@/services/gateway-api";
import { gatewayQueryKeys } from "@/lib/api/query-keys";
import { useSession } from "@/hooks/use-session";

function useCollection<T>(
  service: string,
  params: CollectionParams | undefined,
  load: (signal: AbortSignal) => Promise<T>,
  active = true,
) {
  const { state } = useSession();
  const orgId =
    state.status === "authenticated" && state.session?.source === "server"
      ? state.session.activeOrganizationId
      : null;
  const enabled = Boolean(orgId) && active;
  const stableParams = useMemo(
    () => params ?? {},
    [JSON.stringify(params ?? {})],
  );
  return useQuery({
    queryKey: gatewayQueryKeys.collection(service, orgId, stableParams),
    queryFn: ({ signal }) => load(signal),
    enabled,
  });
}

export const useAgents = (params?: CollectionParams) =>
  useCollection("agents", params, (signal) =>
    gatewayServices.agents.list(params, signal),
  );
export function useAgent(agentId: string) {
  const { state } = useSession();
  const orgId =
    state.status === "authenticated" && state.session?.source === "server"
      ? state.session.activeOrganizationId
      : null;
  const isUuid =
    /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(
      agentId,
    );
  return useQuery({
    queryKey: gatewayQueryKeys.detail("agents", orgId, agentId),
    queryFn: ({ signal }) =>
      gatewayServices.agents.list({ limit: 1, id: agentId }, signal),
    enabled: Boolean(orgId && isUuid),
  });
}
export const useStoredSessions = (params?: CollectionParams) =>
  useCollection("sessions", params, (signal) =>
    gatewayServices.sessions.list(params, signal),
  );
export const useSecurityAssessments = (params?: CollectionParams) =>
  useCollection("security-assessments", params, (signal) =>
    gatewayServices.securityAssessments.list(params, signal),
  );
export const useRiskAssessments = (params?: CollectionParams) =>
  useCollection("risk-assessments", params, (signal) =>
    gatewayServices.riskAssessments.list(params, signal),
  );
export const useEvents = (params?: CollectionParams, active = true) =>
  useCollection(
    "events",
    params,
    (signal) => gatewayServices.events.list(params, signal),
    active,
  );
export const useApprovals = (params?: CollectionParams) =>
  useCollection("approvals", params, (signal) =>
    gatewayServices.approvals.list(params, signal),
  );
export const usePolicies = (params?: CollectionParams) =>
  useCollection("policies", params, (signal) =>
    gatewayServices.policies.list(params, signal),
  );
export const useAudit = (params?: CollectionParams) =>
  useCollection("audit", params, (signal) =>
    gatewayServices.audit.list(params, signal),
  );
export const useModels = (params?: CollectionParams) =>
  useCollection("models", params, (signal) =>
    gatewayServices.models.list(params, signal),
  );
export const useExperiments = (params?: CollectionParams) =>
  useCollection("experiments", params, (signal) =>
    gatewayServices.experiments.list(params, signal),
  );
export const useBenchmarks = (params?: CollectionParams) =>
  useCollection("benchmarks", params, (signal) =>
    gatewayServices.benchmarks.list(params, signal),
  );

export function useRiskAssessment(assessmentId: string | undefined) {
  const { state } = useSession();
  const orgId =
    state.status === "authenticated" && state.session?.source === "server"
      ? state.session.activeOrganizationId
      : null;
  return useQuery({
    queryKey: gatewayQueryKeys.detail(
      "risk-assessments",
      orgId,
      assessmentId ?? "",
    ),
    queryFn: ({ signal }) =>
      gatewayServices.riskAssessments.get(assessmentId!, signal),
    enabled: Boolean(orgId && assessmentId),
  });
}

export function useDashboard() {
  const { state } = useSession();
  const orgId =
    state.status === "authenticated" && state.session?.source === "server"
      ? state.session.activeOrganizationId
      : null;
  return useQuery({
    queryKey: ["gateway", "dashboard", orgId],
    queryFn: ({ signal }) => gatewayServices.dashboard.get(signal),
    enabled: Boolean(orgId),
  });
}

export function useGatewayReadiness(refreshInterval: number | false = false) {
  const { state } = useSession();
  const serverSession =
    state.status === "authenticated" && state.session?.source === "server";
  return useQuery({
    queryKey: ["gateway", "health", "ready"],
    queryFn: async ({ signal }) => {
      const start = performance.now();
      const response = await gatewayServices.health.ready(signal);
      return { ...response, roundTripMs: performance.now() - start };
    },
    enabled: Boolean(serverSession),
    staleTime: 60_000,
    refetchInterval: refreshInterval,
    retry: false,
  });
}

export function usePublicSettings() {
  const { state } = useSession();
  const orgId =
    state.status === "authenticated" && state.session?.source === "server"
      ? state.session.activeOrganizationId
      : null;
  return useQuery({
    queryKey: ["gateway", "settings", orgId],
    queryFn: ({ signal }) => gatewayServices.settings.get(signal),
    enabled: Boolean(orgId),
  });
}

/** Read freshness and provenance alongside cached data; stale responses remain explicitly identified. */
export function useQueryFreshness(query: {
  dataUpdatedAt: number;
  isFetching: boolean;
  isStale: boolean;
  isError: boolean;
  data?: { source?: string };
}) {
  return {
    state: query.isError
      ? ("error" as const)
      : query.isFetching
        ? ("refreshing" as const)
        : !query.data
          ? ("loading" as const)
          : query.isStale
            ? ("stale" as const)
            : ("current" as const),
    source: query.data?.source ?? "unknown",
    updatedAt: query.dataUpdatedAt ? new Date(query.dataUpdatedAt) : null,
  };
}

export function useSubmitRiskAssessment() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (
      body: Parameters<typeof gatewayServices.riskAssessments.submit>[0],
    ) => gatewayServices.riskAssessments.submit(body),
    onSuccess: () =>
      queryClient.invalidateQueries({
        queryKey: gatewayQueryKeys.service("risk-assessments"),
      }),
    retry: false,
  });
}

export function useInvalidateGatewayService() {
  const queryClient = useQueryClient();
  return (service: string) =>
    queryClient.invalidateQueries({
      queryKey: gatewayQueryKeys.service(service),
    });
}
