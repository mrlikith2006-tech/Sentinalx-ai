import { z } from "zod";
import { apiConfig } from "@/lib/api/config";
import { authenticatedFetch } from "@/services/authenticated-fetch";
import {
  benchmarkJob,
  benchmarkRequest,
  type BenchmarkRequest,
} from "@/lib/api/twin-benchmark-contract";

const uuid = z.uuid();
const count = z.number().int().nonnegative();
const timestamp = z.iso.datetime({ offset: true });
export const twinState = z.enum([
  "pending",
  "running",
  "paused",
  "completed",
  "failed",
  "cancelled",
]);
export type TwinState = z.infer<typeof twinState>;

function page<T extends z.ZodType>(item: T) {
  return z.object({
    items: z.array(item).max(200),
    total: count,
    offset: count,
    limit: count.max(200),
    has_more: z.boolean(),
  });
}

const simulation = z.object({
  simulation_id: uuid,
  organization_id: uuid,
  name: z.string(),
  state: twinState,
  scenario_id: z.string().nullable(),
  created_at: timestamp,
  clock_seconds: z.number().nonnegative(),
  event_count: count,
});
const scenario = z.object({
  scenario_id: z.string(),
  objective: z.string(),
  participants: z.array(z.string()),
  resources: z.array(z.string()),
  expected_outcomes: z.array(z.string()),
  seed: z.number().int(),
  time_limit_seconds: z.number().positive(),
  suite: z.literal("normal_operations"),
});
const event = z.object({
  event_id: uuid,
  simulation_id: uuid,
  occurred_at: timestamp,
  kind: z.string(),
  severity: z.string(),
  activity: z.string().nullable(),
  correlation_id: uuid.nullable(),
});
const report = z.object({
  simulation_id: uuid,
  state: twinState,
  completed_at: timestamp.nullable(),
  report: z.object({
    scenario: z.string().optional(),
    outcome: z.string().optional(),
    events_generated: count.optional(),
    events: count.optional(),
    sessions: count.optional(),
    metrics: z
      .object({
        task_completion_rate: z.number().nullish(),
        authorized_success_rate: z.number().nullish(),
        false_positive_rate: z.number().nullish(),
        avg_latency_ms: z.number().nullish(),
        latency_p95_ms: z.number().nullish(),
        resource_events: count.optional(),
        reproducibility: z.number().nullish(),
        isolation_violations: count.optional(),
        unauthorized_grants: count.optional(),
        audit_coverage: z.number().nullish(),
        error_rate: z.number().nullish(),
      })
      .optional(),
  }),
});
const history = simulation
  .pick({ simulation_id: true, name: true, state: true, created_at: true })
  .extend({ duration_seconds: z.number().nonnegative().nullable() });
const dataset = z.object({
  dataset_id: z.string(),
  version: z.string(),
  counts: z.record(z.string(), count),
  entities: count,
  content_sha256: z.string().regex(/^[a-f0-9]{64}$/),
  license_id: z.literal("LicenseRef-SentinelAI-Synthetic-1.0"),
});
const resources = z.object({
  organization_id: uuid,
  active_simulations: count,
  queued_jobs: count,
  events_processed: count,
  resource_limits: z.record(z.string(), z.number()),
  utilization: z.record(z.string(), z.number()),
});
const policy = z.object({
  report_hash: z.string().regex(/^[a-f0-9]{16}$/),
  comparison: z.object({
    baseline: z.object({
      name: z.string(),
      version_id: z.string(),
      accuracy: z.number().min(0).max(1),
    }),
    candidate: z.object({
      name: z.string(),
      version_id: z.string(),
      accuracy: z.number().min(0).max(1),
    }),
    flipped_count: count,
    recommendation: z.object({
      direction: z.string(),
      requires_human_review: z.literal(true),
      auto_apply: z.literal(false),
    }),
  }),
});

export const enterpriseConfig = z.strictObject({
  orgs: z.number().int().min(1).max(50),
  departments_per_org: z.number().int().min(1).max(20),
  employees_per_dept: count.max(200),
  agents_per_org: count.max(50),
  docs_per_dept: count.max(100),
  seed: z.number().int().refine(Number.isSafeInteger),
});

const createSchema = z.strictObject({
  name: z.string().trim().min(1).max(128),
  scenario_id: z.string().min(1).max(128),
});
const errorSchema = z.object({
  code: z.enum([
    "twin.not_found",
    "twin.invalid_input",
    "twin.unauthorized",
    "twin.forbidden",
    "twin.conflict",
    "twin.timeout",
    "twin.unavailable",
    "twin.not_implemented",
  ]),
});

export class TwinApiError extends Error {
  constructor(
    readonly code: string,
    readonly status?: number,
  ) {
    super(
      status === 409
        ? "The simulation state changed. Review its latest state before trying again."
        : status === 401 || status === 403
          ? "The Twin service could not authorize this request."
          : "The Twin service could not complete this request.",
    );
  }
}

async function request<T extends z.ZodType>(
  path: string,
  schema: T,
  options: {
    signal?: AbortSignal;
    body?: object;
    post?: boolean;
    notifyForbidden?: boolean;
  } = {},
): Promise<z.output<T>> {
  const post = options.post || options.body !== undefined;
  const timeout = AbortSignal.timeout(
    post ? apiConfig.submitTimeoutMs : apiConfig.readTimeoutMs,
  );
  const signal = options.signal
    ? AbortSignal.any([options.signal, timeout])
    : timeout;
  let response: Response;
  try {
    response = await authenticatedFetch(
      `/twin/v1/${path}`,
      {
        method: post ? "POST" : "GET",
        signal,
        redirect: "error",
        headers: options.body
          ? { "Content-Type": "application/json" }
          : undefined,
        body: options.body ? JSON.stringify(options.body) : undefined,
      },
      fetch,
      { notifyForbidden: options.notifyForbidden },
    );
  } catch (error) {
    if (options.signal?.aborted) throw error;
    throw new TwinApiError(
      timeout.aborted ? "twin.timeout" : "twin.unavailable",
    );
  }
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = errorSchema.safeParse(body);
    throw new TwinApiError(
      detail.success ? detail.data.code : `http_${response.status}`,
      response.status,
    );
  }
  const parsed = schema.safeParse(body);
  if (!parsed.success) throw new TwinApiError("twin.invalid_response");
  return parsed.data;
}

const byId = (id: string) => `simulations/${uuid.parse(id)}`;
const pagination = (offset: number) =>
  new URLSearchParams({
    limit: "20",
    offset: String(count.parse(offset)),
  }).toString();
function scoped<T extends { organization_id: string }>(item: T, org: string) {
  if (item.organization_id.toLowerCase() !== org.toLowerCase())
    throw new TwinApiError("twin.organization_mismatch");
  return item;
}
function forSimulation<T extends { simulation_id: string }>(
  item: T,
  id: string,
) {
  if (item.simulation_id !== id)
    throw new TwinApiError("twin.simulation_mismatch");
  return item;
}

export type TwinAction = "start" | "pause" | "resume" | "cancel";
export type Simulation = z.infer<typeof simulation>;
export type SimulationResult = z.infer<typeof report>;
export type Dataset = z.infer<typeof dataset>;
export type EnterpriseConfig = z.infer<typeof enterpriseConfig>;

export const digitalTwinApi = {
  submitBenchmark: (body: BenchmarkRequest) =>
    request("benchmarks", benchmarkJob, { body: benchmarkRequest.parse(body) }),
  benchmark: async (id: string, signal: AbortSignal) => {
    const result = await request(`benchmarks/${uuid.parse(id)}`, benchmarkJob, {
      signal,
    });
    if (result.job_id.toLowerCase() !== id.toLowerCase())
      throw new TwinApiError("twin.benchmark_mismatch");
    return result;
  },
  catalog: (signal: AbortSignal) =>
    request("scenarios?limit=200", page(scenario), { signal }),
  list: async (
    org: string,
    offset: number,
    signal: AbortSignal,
    notifyForbidden = true,
  ) => {
    const result = await request(
      `simulations?${pagination(offset)}`,
      page(simulation),
      { signal, notifyForbidden },
    );
    result.items.forEach((item) => scoped(item, org));
    return result;
  },
  detail: async (
    org: string,
    id: string,
    signal: AbortSignal,
    notifyForbidden = true,
  ) =>
    forSimulation(
      scoped(
        await request(byId(id), simulation, { signal, notifyForbidden }),
        org,
      ),
      id,
    ),
  create: async (org: string, body: z.input<typeof createSchema>) =>
    scoped(
      await request("simulations", simulation, {
        body: createSchema.parse(body),
      }),
      org,
    ),
  action: async (org: string, id: string, action: TwinAction) =>
    forSimulation(
      scoped(
        await request(`${byId(id)}/${action}`, simulation, { post: true }),
        org,
      ),
      id,
    ),
  events: async (id: string, offset: number, signal: AbortSignal) => {
    const result = await request(
      `${byId(id)}/events?${pagination(offset)}`,
      page(event),
      { signal },
    );
    result.items.forEach((item) => forSimulation(item, id));
    return result;
  },
  result: async (id: string, signal: AbortSignal) =>
    forSimulation(await request(`${byId(id)}/result`, report, { signal }), id),
  history: (offset: number, signal: AbortSignal) =>
    request(`simulations/history?${pagination(offset)}`, page(history), {
      signal,
    }),
  resources: async (org: string, signal: AbortSignal) =>
    scoped(await request("resources", resources, { signal }), org),
  generate: (config: EnterpriseConfig) =>
    request("datasets/generate", dataset, {
      body: { config: enterpriseConfig.parse(config), export_format: "json" },
    }),
  simulatePolicy: (candidateMayRead: boolean) => {
    const grant = {
      permission: "resources.read",
      resource_type: "synthetic_document",
      resource_id: "fixture-handbook",
      subject_ref: "00000000-0000-4000-8000-000000000420",
      action: "read",
    };
    return request("policy/simulate", policy, {
      body: {
        baseline: { name: "Synthetic baseline", grants: [grant] },
        candidate: {
          name: "Synthetic candidate",
          grants: candidateMayRead ? [grant] : [],
        },
        requests: [
          { ...grant, request_id: "fixture-read", expected_permitted: true },
        ],
      },
    });
  },
};
