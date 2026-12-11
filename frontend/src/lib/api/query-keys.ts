import type { CollectionParams } from "@/types/api";

export const gatewayQueryKeys = {
  all: ["gateway"] as const,
  service: (service: string) => ["gateway", service] as const,
  collection: (
    service: string,
    organizationId: string | null,
    params: CollectionParams = {},
  ) => ["gateway", service, "collection", organizationId, params] as const,
  detail: (service: string, organizationId: string | null, id: string) =>
    ["gateway", service, "detail", organizationId, id] as const,
};

export const queryKeyServiceNames = [
  "agents",
  "sessions",
  "security-assessments",
  "risk-assessments",
  "events",
  "approvals",
  "policies",
  "audit",
  "models",
  "behavior",
  "graph",
  "explainability",
  "mcp",
  "rag",
  "privacy",
  "digital-twin",
  "experiments",
  "benchmarks",
  "dashboard",
  "reports",
  "settings",
] as const;
