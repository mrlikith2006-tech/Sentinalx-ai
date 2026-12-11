import { z } from "zod";

const message = z.string().max(2400);
const tier = z.enum(["low", "moderate", "high"]);
const unit = z.number().min(0).max(1);
const direction = z.enum(["increases", "decreases", "neutral"]);
const bucket = z.enum(["low", "typical", "high", "unknown"]);
const versions = z.object({
  schema_version: z.literal("1.0.0"),
  method_version: z.literal("1.0.0"),
});

const chart = z.discriminatedUnion("chart", [
  z.object({
    chart: z.literal("waterfall"),
    series: z
      .array(
        z.object({
          label: message,
          contribution: z.number(),
          cumulative: z.number(),
          direction,
          bucket,
        }),
      )
      .max(100),
    notes: z.array(message),
  }),
  z.object({
    chart: z.literal("bars"),
    series: z
      .array(
        z.object({
          label: message,
          value: z.number().nonnegative(),
          share: unit,
          direction,
          rank: z.number().int().positive(),
        }),
      )
      .max(100),
    notes: z.array(message),
  }),
  z.object({
    chart: z.enum(["evidence_table", "graph_evidence"]),
  }),
]);

// The view retains only the fields it renders or exports from DeepSeek's
// to_frontend() payload. Raw inputs and arbitrary provenance are discarded.
export const ExplanationViewSchema = versions.extend({
  explanation_id: z.uuid(),
  generated_at: z.iso.datetime({ offset: true }),
  kind: z.enum([
    "global_model",
    "local_prediction",
    "detector_contributions",
    "behavioral_anomaly",
    "graph_node_risk",
    "graph_relationship_risk",
    "composite_assessment",
  ]),
  subject_id: message,
  model: z.object({
    model_id: message.nullable(),
    model_version: message.nullable(),
  }),
  score: z.object({
    label: message,
    value: z.number().nullable(),
    baseline: z.number().nullable(),
  }),
  confidence: z.object({ value: unit, tier, coverage: unit }),
  uncertainty: z.object({
    score: unit,
    tier,
    reasons: z.array(message),
    interpretation: message,
  }),
  summary: z.object({
    headline: message,
    narrative: message,
    top_factors: z.array(message),
    review_recommended: z.boolean(),
    caveats: z.array(message),
  }),
  evidence: z
    .array(
      z.object({
        evidence_id: message,
        label: message,
        kind: z.enum([
          "global_importance",
          "feature_attribution",
          "detector",
          "behavioral_signal",
          "graph_structure",
          "graph_neighbor",
        ]),
        contribution: z.number(),
        abs_contribution: z.number().nonnegative(),
        share: unit,
        direction,
        confidence: unit,
        rank: z.number().int().positive(),
        bucket,
        available: z.boolean(),
        description: message,
      }),
    )
    .max(100),
  charts: z.array(chart).max(8),
  versions,
  provenance: z.object({
    attribution_method: message.optional(),
    importance_method: message.optional(),
  }),
  state: z.object({
    degraded: z.boolean(),
    timeout_reached: z.boolean(),
    cache_hit: z.boolean(),
    elapsed_ms: z.number().nonnegative(),
  }),
  explanation_hash: z.string().regex(/^sha256:[a-f0-9]{64}$/),
  association_only: z.literal(true),
  causal_claim: z.literal(false),
  advisory: z.literal(true),
  authorization_effect: z.literal("none"),
  limitations: z.array(message),
});

export type Explanation = z.infer<typeof ExplanationViewSchema>;
