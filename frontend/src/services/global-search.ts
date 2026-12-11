import { z } from "zod";
import { ApiClient } from "@/lib/api/client";
import { ApiError } from "@/lib/api/api-error";
import { authenticatedFetch } from "./authenticated-fetch";
import { createGatewayServices } from "./gateway-api";
import { digitalTwinApi } from "./digital-twin-api";

const gateway = createGatewayServices(
  new ApiClient({
    transport: (input, init) =>
      authenticatedFetch(input, init, fetch, { notifyForbidden: false }),
  }),
);

export const searchCategories = [
  ["agents", "AI agents", "/agent-management"],
  ["events", "Security events", "/threat-monitoring"],
  ["risk", "Risk assessments", "/risk-analysis"],
  ["policies", "Policies", "/zero-trust"],
  ["approvals", "Approval requests", "/zero-trust"],
  ["documents", "Knowledge documents", "/rag-security"],
  ["simulations", "Simulation records", "/digital-twin"],
  ["experiments", "Research experiments", "/research-lab"],
  ["reports", "Reports", "/reports"],
  ["audit", "Audit records", "/audit-center"],
] as const;

export type SearchCategory = (typeof searchCategories)[number][0];
export type SearchResult = {
  key: string;
  title: string;
  description: string;
  href: string;
  category: SearchCategory | "navigation";
  source: string;
  exact?: boolean;
};
export type ArchiveSearch = { id: string; title: string }[];

const limit = 50;
export const isSearchUuid = (value: string) =>
  z.uuid().safeParse(value).success;
const exactLink = (page: string, field: string, id: string) =>
  `${page}?${field}=${encodeURIComponent(id)}`;

export async function readSearchCollection(
  category: SearchCategory,
  organization: string,
  signal: AbortSignal,
  id?: string,
): Promise<SearchResult[]> {
  const source = "Authorized Gateway reference";
  const params = {
    limit: id ? 1 : limit,
    sort: "-created_at" as const,
    ...(id && { id }),
  };
  const base =
    searchCategories.find((row) => row[0] === category)?.[2] ?? "/dashboard";
  const row = (
    key: string,
    title: string,
    description: string,
    href = base,
    exact = false,
  ): SearchResult => ({
    key: `${category}:${key}`,
    title,
    description,
    href,
    category,
    source,
    exact,
  });
  const requireLive = <T>(response: {
    source: string;
    data: { items: T[] };
  }) => {
    if (response.source !== "live")
      throw new Error("Mock collections are excluded.");
    return response.data.items;
  };
  const requireOrg = (value: string) => {
    if (value.toLowerCase() !== organization.toLowerCase()) {
      throw new ApiError({
        kind: "response-validation",
        code: "search_scope_mismatch",
        method: "GET",
        message: "Unexpected organization scope.",
      });
    }
  };

  switch (category) {
    case "agents":
      return requireLive(await gateway.agents.list(params, signal)).map(
        (item) =>
          row(
            item.id,
            `Agent ${item.agent_ref}`,
            `Record ${item.id}`,
            `${base}/${encodeURIComponent(item.id)}`,
            true,
          ),
      );
    case "events":
      return requireLive(await gateway.events.list(params, signal)).flatMap(
        (item) => {
          requireOrg(item.organization_id);
          return item.event_id
            ? [
                row(
                  item.event_id,
                  item.kind,
                  `Event ${item.event_id} · Correlation ${item.correlation_id}`,
                  exactLink(base, "event", item.event_id),
                  true,
                ),
              ]
            : [];
        },
      );
    case "risk":
      return requireLive(
        await gateway.riskAssessments.list(params, signal),
      ).map((item) => {
        requireOrg(item.context.organization_id);
        const category =
          item.explanation.score === null
            ? "UNKNOWN"
            : item.explanation.category;
        return row(
          item.assessment_id,
          `${category} risk assessment`,
          item.assessment_id,
        );
      });
    case "policies":
      return requireLive(await gateway.policies.list(params, signal)).map(
        (item) =>
          row(
            item.id,
            `Policy ${item.policy_ref}`,
            `Version ${item.version} · Record ${item.id}`,
          ),
      );
    case "approvals":
      return requireLive(await gateway.approvals.list(params, signal)).map(
        (item) =>
          row(
            item.id,
            `Approval ${item.approval_ref}`,
            `Event ${item.event_id} · Record ${item.id}`,
          ),
      );
    case "audit":
      return requireLive(await gateway.audit.list(params, signal)).map((item) =>
        row(
          item.id,
          `Audit ${item.audit_ref}`,
          `Event ${item.event_id} · Record ${item.id}`,
        ),
      );
    case "experiments":
      return requireLive(await gateway.experiments.list(params, signal)).map(
        (item) =>
          row(
            item.id,
            `Experiment ${item.experiment_ref}`,
            `Dataset ${item.dataset_ref} · Record ${item.id}`,
          ),
      );
    case "simulations": {
      const simulations = id
        ? [await digitalTwinApi.detail(organization, id, signal, false)]
        : (await digitalTwinApi.list(organization, 0, signal, false)).items;
      return simulations.map((item) => ({
        ...row(
          item.simulation_id,
          item.name,
          `${item.state} · ${item.simulation_id}`,
          exactLink(base, "simulation", item.simulation_id),
          true,
        ),
        source: "Authorized Twin record",
      }));
    }
    default:
      return [];
  }
}
