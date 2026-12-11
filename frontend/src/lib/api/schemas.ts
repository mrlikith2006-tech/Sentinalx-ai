import { z } from "zod";
import type { ApiPage } from "@/types/api";

const UuidSchema = z.uuid();
const DateTimeSchema = z.iso.datetime({ offset: true });
const PercentSchema = z.number().min(0).max(100);
const UnitIntervalSchema = z.number().min(0).max(1);

export const CollectionParamsSchema = z.strictObject({
  limit: z.number().int().min(1).max(100).optional(),
  offset: z.number().int().min(0).max(100_000).optional(),
  sort: z.enum(["created_at", "-created_at"]).optional(),
  since: DateTimeSchema.optional(),
  id: UuidSchema.optional(),
});

function pageSchema<T>(item: z.ZodType<T>): z.ZodType<ApiPage<T>> {
  return z.strictObject({
    items: z.array(item),
    offset: z.number().int().nonnegative(),
    limit: z.number().int().min(1),
    has_more: z.boolean(),
  });
}

export function envelopeSchema<T>(data: z.ZodType<T>) {
  return z.strictObject({ data, request_id: UuidSchema });
}

export const AgentSchema = z.strictObject({
  id: UuidSchema,
  created_at: DateTimeSchema,
  agent_ref: UuidSchema,
});

export const SessionMetadataSchema = z.strictObject({
  id: UuidSchema,
  created_at: DateTimeSchema,
  agent_id: UuidSchema,
  user_id: UuidSchema,
  session_ref: UuidSchema,
});

export const AssessmentRecordSchema = z.strictObject({
  id: UuidSchema,
  created_at: DateTimeSchema,
  session_id: UuidSchema,
  policy_id: UuidSchema,
  request_id: UuidSchema,
  kind: z.string(),
});

export const ApprovalSchema = z.strictObject({
  id: UuidSchema,
  created_at: DateTimeSchema,
  approval_ref: UuidSchema,
  event_id: UuidSchema,
});

export const PolicySchema = z.strictObject({
  id: UuidSchema,
  created_at: DateTimeSchema,
  policy_ref: UuidSchema,
  version: z.string(),
});

export const AuditSchema = z.strictObject({
  id: UuidSchema,
  created_at: DateTimeSchema,
  audit_ref: UuidSchema,
  event_id: UuidSchema,
});

export const ModelSchema = z.strictObject({
  id: UuidSchema,
  created_at: DateTimeSchema,
  model_ref: UuidSchema,
  version: z.string(),
});

export const ExperimentSchema = z.strictObject({
  id: UuidSchema,
  created_at: DateTimeSchema,
  experiment_ref: UuidSchema,
  dataset_ref: UuidSchema,
});

export const BenchmarkSchema = z.strictObject({
  id: UuidSchema,
  created_at: DateTimeSchema,
  experiment_id: UuidSchema,
  metric: z.string(),
  unit: z.string(),
  value: z.number(),
});

export const EventSchema = z.strictObject({
  schema_version: z.literal("1.0").optional(),
  event_id: UuidSchema.optional(),
  correlation_id: UuidSchema,
  organization_id: UuidSchema,
  subject_ref: UuidSchema,
  occurred_at: DateTimeSchema.optional(),
  kind: z.enum([
    "security.assessed",
    "security.blocked",
    "authorization.allowed",
    "authorization.denied",
    "approval.requested",
    "privacy.assessed",
    "privacy.blocked",
    "risk.updated",
    "agent.started",
    "agent.stopped",
    "service.healthy",
    "service.failed",
    "research.started",
    "research.finished",
  ]),
  producer: z.enum([
    "gateway",
    "security",
    "ml",
    "privacy",
    "rag",
    "runtime",
    "twin",
    "monitor",
    "research",
  ]),
});

const ObservationSchema = z.strictObject({
  available: z.boolean(),
  value: PercentSchema.nullable().optional(),
  scale: z.enum(["unit", "percent"]).optional(),
  confidence: UnitIntervalSchema.nullable().optional(),
  observed_at: DateTimeSchema.nullable().optional(),
});

export const RiskSignalsRequestSchema = z.strictObject({
  threat: ObservationSchema.nullable().optional(),
  behavior: ObservationSchema.nullable().optional(),
  graph: ObservationSchema.nullable().optional(),
  privacy: ObservationSchema.nullable().optional(),
  rag_integrity: ObservationSchema.nullable().optional(),
  agent_trust: ObservationSchema.nullable().optional(),
});
const SignalsSchema = RiskSignalsRequestSchema;

const WeightsSchema = z.strictObject({
  threat: z.number().int().min(1).max(100).optional(),
  behavior: z.number().int().min(1).max(100).optional(),
  graph: z.number().int().min(1).max(100).optional(),
  privacy: z.number().int().min(1).max(100).optional(),
  rag_integrity: z.number().int().min(1).max(100).optional(),
  agent_trust: z.number().int().min(1).max(100).optional(),
});

const ScoringConfigSchema = z.strictObject({
  version: z.number().int().min(1).optional(),
  weights: WeightsSchema.optional(),
  min_coverage: UnitIntervalSchema.optional(),
  medium: UnitIntervalSchema.optional(),
  high: UnitIntervalSchema.optional(),
  critical: UnitIntervalSchema.optional(),
  max_age_seconds: z.number().int().min(1).max(86_400).optional(),
});

const AttributionSchema = z.strictObject({
  factor: z.enum([
    "threat",
    "behavior",
    "graph",
    "privacy",
    "rag_integrity",
    "agent_trust",
  ]),
  status: z.enum([
    "used",
    "missing",
    "unavailable",
    "stale",
    "future",
    "zero_confidence",
  ]),
  normalized_risk: UnitIntervalSchema.nullable().optional(),
  effective_weight: z.number().optional(),
  contribution: z.number().nullable().optional(),
});

const ExplanationSchema = z.strictObject({
  score: UnitIntervalSchema.nullable(),
  category: z.enum(["LOW", "MEDIUM", "HIGH", "CRITICAL", "UNKNOWN"]),
  coverage: UnitIntervalSchema,
  factors: z.array(AttributionSchema),
});

const ContextSchema = z.strictObject({
  organization_id: UuidSchema,
  agent_ref: UuidSchema,
  request_id: UuidSchema,
  decision_id: UuidSchema,
  action: z.literal("inference.generate").optional(),
});

export const RiskAssessmentSchema = z.strictObject({
  assessment_id: UuidSchema,
  context: ContextSchema,
  assessed_at: DateTimeSchema,
  config: ScoringConfigSchema,
  review_ref: UuidSchema.nullable(),
  signals: SignalsSchema,
  explanation: ExplanationSchema,
});

export const ServiceReceiptSchema = z.strictObject({
  operation_id: UuidSchema,
  status: z.literal("accepted"),
});

export const DashboardSchema = z.strictObject({
  organization_id: UuidSchema,
  events_path: z.literal("/api/v1/events").optional(),
  live_events_path: z.literal("/api/v1/events/ws").optional(),
});

export const SettingsSchema = z.strictObject({
  api_version: z.literal("v1").optional(),
  max_page_size: z.literal(100).optional(),
  requests_per_minute: z.number().int().nonnegative(),
});

export const AnalysisRequestSchema = z.strictObject({
  evidence_ref: UuidSchema,
});
export const BehaviorRequestSchema = z.strictObject({
  evidence_ref: UuidSchema,
  agent_ref: UuidSchema,
});
export const GraphRequestSchema = z.strictObject({
  evidence_ref: UuidSchema,
  graph_ref: UuidSchema,
});
export const ExplanationRequestSchema = z.strictObject({
  evidence_ref: UuidSchema,
  decision_id: UuidSchema,
});
export const ToolReviewRequestSchema = z.strictObject({
  evidence_ref: UuidSchema,
  tool_ref: UuidSchema,
});
export const RetrievalRequestSchema = z.strictObject({
  evidence_ref: UuidSchema,
  collection_ref: UuidSchema,
});
export const PrivacyRequestSchema = z.strictObject({
  evidence_ref: UuidSchema,
  policy_ref: UuidSchema,
});
export const SimulationRequestSchema = z.strictObject({
  evidence_ref: UuidSchema,
  scenario_ref: UuidSchema,
});
export const ReportRequestSchema = z.strictObject({
  evidence_ref: UuidSchema,
  experiment_ref: UuidSchema,
});

const MessageSchema = z.strictObject({
  content: z.string().min(1).max(8192),
  role: z.literal("user").optional(),
});
export const InferenceRequestSchema = z.strictObject({
  model: z.string().min(1).max(64),
  input: z.array(MessageSchema).min(1).max(16),
  agent_ref: UuidSchema.nullable().optional(),
  retrieval_refs: z.array(UuidSchema).max(16).optional(),
});

export const InferenceDecisionSchema = z.object({
  decision_id: UuidSchema,
  outcome: z.enum(["allow", "deny", "approval_required"]),
  output: z.string().nullable().optional(),
  usage: z
    .object({
      input_tokens: z.number().int().nonnegative(),
      output_tokens: z.number().int().nonnegative(),
      source: z.enum(["reported", "estimated"]),
    })
    .nullable()
    .optional(),
  latency_ms: z.number().nonnegative().nullable().optional(),
  approval_ref: UuidSchema.nullable().optional(),
});

export const StatusSchema = z.object({ status: z.string() });
export const AgentPageSchema = pageSchema(AgentSchema);
export const SessionPageSchema = pageSchema(SessionMetadataSchema);
export const SecurityAssessmentPageSchema = pageSchema(AssessmentRecordSchema);
export const ApprovalPageSchema = pageSchema(ApprovalSchema);
export const PolicyPageSchema = pageSchema(PolicySchema);
export const AuditPageSchema = pageSchema(AuditSchema);
export const ModelPageSchema = pageSchema(ModelSchema);
export const ExperimentPageSchema = pageSchema(ExperimentSchema);
export const BenchmarkPageSchema = pageSchema(BenchmarkSchema);
export const EventPageSchema = pageSchema(EventSchema);
export const RiskAssessmentPageSchema = pageSchema(RiskAssessmentSchema);

export const WebSocketEventSchema = z.strictObject({
  schema_version: z.literal("1.0"),
  event_id: UuidSchema,
  correlation_id: UuidSchema,
  organization_id: UuidSchema,
  subject_ref: UuidSchema,
  occurred_at: DateTimeSchema,
  kind: EventSchema.shape.kind,
  producer: EventSchema.shape.producer,
});

export const DashboardFrameSchema = z.discriminatedUnion("type", [
  z.strictObject({
    type: z.literal("dashboard.connected"),
    version: z.literal(1),
  }),
  z.strictObject({
    type: z.literal("dashboard.event"),
    version: z.literal(1),
    category: z.enum([
      "security",
      "authorization",
      "approval",
      "privacy",
      "risk",
      "agent",
      "service",
      "research",
    ]),
    severity: z.enum(["info", "warning", "error"]),
    event: WebSocketEventSchema,
  }),
]);

export type DashboardFrame = z.infer<typeof DashboardFrameSchema>;
