import { z } from "zod";
import { apiClient, type ApiClient } from "@/lib/api/client";
import {
  AgentPageSchema,
  SessionPageSchema,
  SecurityAssessmentPageSchema,
  RiskAssessmentPageSchema,
  RiskAssessmentSchema,
  ApprovalPageSchema,
  PolicyPageSchema,
  AuditPageSchema,
  ModelPageSchema,
  ExperimentPageSchema,
  BenchmarkPageSchema,
  EventPageSchema,
  DashboardSchema,
  SettingsSchema,
  ServiceReceiptSchema,
  StatusSchema,
  RiskSignalsRequestSchema,
  AnalysisRequestSchema,
  BehaviorRequestSchema,
  GraphRequestSchema,
  ExplanationRequestSchema,
  ToolReviewRequestSchema,
  RetrievalRequestSchema,
  PrivacyRequestSchema,
  SimulationRequestSchema,
  ReportRequestSchema,
  InferenceRequestSchema,
  InferenceDecisionSchema,
} from "@/lib/api/schemas";
import type { CollectionParams } from "@/types/api";

function collection<Schema extends z.ZodType>(
  client: ApiClient,
  path: string,
  schema: Schema,
  params?: CollectionParams,
  signal?: AbortSignal,
) {
  return client.get<z.infer<Schema>>(
    path,
    schema as z.ZodType<z.infer<Schema>>,
    { query: params, signal },
  );
}

export function createGatewayServices(client: ApiClient = apiClient) {
  return {
    agents: {
      list: (params?: CollectionParams, signal?: AbortSignal) =>
        collection(client, "/agents", AgentPageSchema, params, signal),
    },
    sessions: {
      list: (params?: CollectionParams, signal?: AbortSignal) =>
        collection(client, "/sessions", SessionPageSchema, params, signal),
    },
    securityAssessments: {
      list: (params?: CollectionParams, signal?: AbortSignal) =>
        collection(
          client,
          "/security/assessments",
          SecurityAssessmentPageSchema,
          params,
          signal,
        ),
      submit: (
        body: typeof AnalysisRequestSchema._output,
        signal?: AbortSignal,
      ) =>
        client.post(
          "/security/assessments",
          body,
          AnalysisRequestSchema,
          ServiceReceiptSchema,
          { signal },
        ),
    },
    riskAssessments: {
      list: (params?: CollectionParams, signal?: AbortSignal) =>
        collection(
          client,
          "/risk/assessments",
          RiskAssessmentPageSchema,
          params,
          signal,
        ),
      get: (assessmentId: string, signal?: AbortSignal) =>
        client.get(
          `/risk/assessments/${encodeURIComponent(assessmentId)}`,
          RiskAssessmentSchema,
          { signal },
        ),
      submit: (
        body: typeof RiskSignalsRequestSchema._output,
        signal?: AbortSignal,
      ) =>
        client.post(
          "/risk/assessments",
          body,
          RiskSignalsRequestSchema,
          RiskAssessmentSchema,
          { signal },
        ),
    },
    events: {
      list: (params?: CollectionParams, signal?: AbortSignal) =>
        collection(client, "/events", EventPageSchema, params, signal),
    },
    approvals: {
      list: (params?: CollectionParams, signal?: AbortSignal) =>
        collection(client, "/approvals", ApprovalPageSchema, params, signal),
    },
    policies: {
      list: (params?: CollectionParams, signal?: AbortSignal) =>
        collection(client, "/policies", PolicyPageSchema, params, signal),
    },
    audit: {
      list: (params?: CollectionParams, signal?: AbortSignal) =>
        collection(client, "/audit", AuditPageSchema, params, signal),
    },
    models: {
      list: (params?: CollectionParams, signal?: AbortSignal) =>
        collection(client, "/models", ModelPageSchema, params, signal),
    },
    behavioralIntelligence: {
      analyze: (
        body: typeof BehaviorRequestSchema._output,
        signal?: AbortSignal,
      ) =>
        client.post(
          "/behavior",
          body,
          BehaviorRequestSchema,
          ServiceReceiptSchema,
          { signal },
        ),
    },
    graphIntelligence: {
      analyze: (
        body: typeof GraphRequestSchema._output,
        signal?: AbortSignal,
      ) =>
        client.post("/graph", body, GraphRequestSchema, ServiceReceiptSchema, {
          signal,
        }),
    },
    explainability: {
      explain: (
        body: typeof ExplanationRequestSchema._output,
        signal?: AbortSignal,
      ) =>
        client.post(
          "/explainability",
          body,
          ExplanationRequestSchema,
          ServiceReceiptSchema,
          { signal },
        ),
    },
    mcp: {
      review: (
        body: typeof ToolReviewRequestSchema._output,
        signal?: AbortSignal,
      ) =>
        client.post(
          "/mcp",
          body,
          ToolReviewRequestSchema,
          ServiceReceiptSchema,
          { signal },
        ),
    },
    rag: {
      inspect: (
        body: typeof RetrievalRequestSchema._output,
        signal?: AbortSignal,
      ) =>
        client.post(
          "/rag",
          body,
          RetrievalRequestSchema,
          ServiceReceiptSchema,
          { signal },
        ),
    },
    privacy: {
      assess: (
        body: typeof PrivacyRequestSchema._output,
        signal?: AbortSignal,
      ) =>
        client.post(
          "/privacy",
          body,
          PrivacyRequestSchema,
          ServiceReceiptSchema,
          { signal },
        ),
    },
    digitalTwin: {
      simulate: (
        body: typeof SimulationRequestSchema._output,
        signal?: AbortSignal,
      ) =>
        client.post(
          "/digital-twin",
          body,
          SimulationRequestSchema,
          ServiceReceiptSchema,
          { signal },
        ),
    },
    experiments: {
      list: (params?: CollectionParams, signal?: AbortSignal) =>
        collection(
          client,
          "/experiments",
          ExperimentPageSchema,
          params,
          signal,
        ),
    },
    benchmarks: {
      list: (params?: CollectionParams, signal?: AbortSignal) =>
        collection(client, "/benchmarks", BenchmarkPageSchema, params, signal),
    },
    dashboard: {
      get: (signal?: AbortSignal) =>
        client.get("/dashboard", DashboardSchema, { signal }),
    },
    health: {
      live: (signal?: AbortSignal) =>
        client.get("/health/live", StatusSchema, { signal }),
      ready: (signal?: AbortSignal) =>
        client.get("/health/ready", StatusSchema, { signal }),
    },
    reports: {
      request: (
        body: typeof ReportRequestSchema._output,
        signal?: AbortSignal,
      ) =>
        client.post(
          "/reports",
          body,
          ReportRequestSchema,
          ServiceReceiptSchema,
          { signal },
        ),
    },
    settings: {
      get: (signal?: AbortSignal) =>
        client.get("/settings", SettingsSchema, { signal }),
    },
    inference: {
      submit: (
        body: typeof InferenceRequestSchema._output,
        signal?: AbortSignal,
      ) =>
        client.post(
          "/inference",
          body,
          InferenceRequestSchema,
          InferenceDecisionSchema,
          { signal },
        ),
    },
  };
}

export const gatewayServices = createGatewayServices();
export type GatewayServices = ReturnType<typeof createGatewayServices>;
