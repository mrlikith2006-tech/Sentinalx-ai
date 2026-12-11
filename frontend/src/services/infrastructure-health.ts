import { z } from "zod";
import { ApiError } from "@/lib/api/api-error";
import { authenticatedFetch } from "./authenticated-fetch";

const twinHealth = z.object({
  status: z.enum(["healthy", "degraded", "unavailable"]),
  version: z.string().max(64),
  uptime_seconds: z.number().nonnegative(),
  checks: z.object({
    engine: z.boolean().optional(),
    job_manager: z.boolean().optional(),
    scenarios: z.boolean().optional(),
    benchmarks: z.boolean().optional(),
  }),
});

export async function readTwinHealth(signal: AbortSignal) {
  const start = performance.now();
  const timeout = AbortSignal.timeout(5000);
  let response: Response;
  try {
    response = await authenticatedFetch("/twin/health", {
      signal: AbortSignal.any([signal, timeout]),
      headers: { Accept: "application/json" },
      redirect: "error",
    });
  } catch (error) {
    if (signal.aborted) throw error;
    throw new ApiError({
      kind: timeout.aborted ? "timeout" : "network",
      method: "GET",
      message: "The Twin health check could not be completed.",
      code: "twin_probe_failed",
    });
  }
  if (!response.ok) {
    throw new ApiError({
      kind: "http",
      status: response.status,
      method: "GET",
      message: "The Twin health check did not return a successful response.",
      code: "twin_probe_http_error",
    });
  }
  const parsed = twinHealth.safeParse(await response.json().catch(() => null));
  if (!parsed.success) {
    throw new ApiError({
      kind: "response-validation",
      method: "GET",
      message: "Twin health data does not match its contract.",
      code: "twin_probe_invalid_response",
    });
  }
  return {
    data: parsed.data,
    roundTripMs: performance.now() - start,
    receivedAt: new Date().toISOString(),
  };
}
