import { z } from "zod";

const ScalarSchema = z.union([z.string(), z.number(), z.boolean()]);
const RiskLabelSchema = z.enum([
  "BENIGN",
  "SUSPICIOUS",
  "HIGH_RISK",
  "UNKNOWN",
]);

export const GraphNodeSchema = z.object({
  node_id: z.string().min(1),
  node_type: z.enum([
    "ai_agent",
    "tool",
    "service",
    "session",
    "resource",
    "security_event",
    "policy",
  ]),
  display_name: z.string(),
  observed_at: z.iso.datetime({ offset: true }),
  attributes: z.record(z.string(), ScalarSchema),
  risk_score: z.number().min(0).max(1).nullable(),
  risk_label: RiskLabelSchema.nullable(),
});

export const GraphEdgeSchema = z.object({
  edge_id: z.string().min(1),
  edge_type: z.enum([
    "agent_tool",
    "agent_service",
    "session_ownership",
    "resource_access",
    "service_dependency",
    "security_event_association",
    "policy_reference",
  ]),
  source_id: z.string().min(1),
  target_id: z.string().min(1),
  observed_at: z.iso.datetime({ offset: true }),
  attributes: z.record(z.string(), ScalarSchema),
  risk_score: z.number().min(0).max(1).nullable(),
  risk_label: RiskLabelSchema.nullable(),
});

export const GraphVisualizationSchema = z.object({
  schema_version: z.string(),
  organization_id: z.string(),
  snapshot_id: z.string(),
  cutoff: z.iso.datetime({ offset: true }),
  nodes: z.array(GraphNodeSchema),
  edges: z.array(GraphEdgeSchema),
  legend: z.record(z.string(), z.unknown()),
  summary: z.object({
    displayed_nodes: z.number().int().nonnegative(),
    displayed_edges: z.number().int().nonnegative(),
    total_nodes: z.number().int().nonnegative(),
    total_edges: z.number().int().nonnegative(),
    synthetic: z.boolean(),
    risk_scores_are_advisory: z.boolean(),
  }),
  truncated: z.boolean(),
  advisory_only: z.literal(true),
  authorization_effect: z.literal("none"),
});

export const GraphSnapshotSchema = z.object({
  graph: GraphVisualizationSchema,
  statistics: z.object({
    organization_id: z.string(),
    snapshot_id: z.string(),
    cutoff: z.iso.datetime({ offset: true }),
    node_count: z.number().int().nonnegative(),
    edge_count: z.number().int().nonnegative(),
    node_type_counts: z.record(z.string(), z.number().int().nonnegative()),
    edge_type_counts: z.record(z.string(), z.number().int().nonnegative()),
    density: z.number().nonnegative(),
    average_degree: z.number().nonnegative(),
    max_degree: z.number().int().nonnegative(),
    degree_std: z.number().nonnegative(),
    weak_components: z.number().int().nonnegative(),
    largest_component_fraction: z.number().min(0).max(1),
    clustering_coefficient: z.number().min(0).max(1),
    isolated_nodes: z.number().int().nonnegative(),
    sensitive_resource_ratio: z.number().min(0).max(1),
    externally_exposed_service_ratio: z.number().min(0).max(1),
    advisory_only: z.literal(true),
    authorization_effect: z.literal("none"),
  }),
});

export const SyntheticGraphFixtureSchema = z.object({
  schema_version: z.literal("1.0.0"),
  source: z.literal("ml_engine.graph_intelligence.SyntheticGraphGenerator"),
  generator_version: z.string(),
  seed: z.number().int(),
  synthetic: z.literal(true),
  advisory_only: z.literal(true),
  authorization_effect: z.literal("none"),
  risk_scores_included: z.literal(false),
  ground_truth_labels_included: z.literal(false),
  organizations: z
    .array(
      z.object({
        organization_id: z.string(),
        split: z.enum(["train", "validation", "test"]),
        snapshots: z.array(GraphSnapshotSchema).min(1),
      }),
    )
    .min(1),
});

export type GraphNode = z.infer<typeof GraphNodeSchema>;
export type GraphEdge = z.infer<typeof GraphEdgeSchema>;
export type GraphVisualization = z.infer<typeof GraphVisualizationSchema>;
export type GraphSnapshot = z.infer<typeof GraphSnapshotSchema>;
export type SyntheticGraphFixture = z.infer<typeof SyntheticGraphFixtureSchema>;

export const NODE_TYPES = [
  "ai_agent",
  "tool",
  "service",
  "session",
  "resource",
  "security_event",
  "policy",
] as const;
export const EDGE_TYPES = [
  "agent_tool",
  "agent_service",
  "session_ownership",
  "resource_access",
  "service_dependency",
  "security_event_association",
  "policy_reference",
] as const;

export const NODE_LABELS: Record<(typeof NODE_TYPES)[number], string> = {
  ai_agent: "AI agent",
  tool: "Approved tool",
  service: "Service",
  session: "Session",
  resource: "Virtual resource",
  security_event: "Security event",
  policy: "Policy reference",
};
export const EDGE_LABELS: Record<(typeof EDGE_TYPES)[number], string> = {
  agent_tool: "Agent uses tool",
  agent_service: "Agent uses service",
  session_ownership: "Agent owns session",
  resource_access: "Session accesses resource",
  service_dependency: "Service dependency",
  security_event_association: "Event association",
  policy_reference: "Policy reference",
};
