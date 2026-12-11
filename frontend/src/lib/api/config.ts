import { z } from "zod";

const ApiConfigSchema = z.strictObject({
  baseUrl: z.string().min(1),
  readTimeoutMs: z.number().int().min(250).max(60_000),
  submitTimeoutMs: z.number().int().min(250).max(60_000),
  maxReadRetries: z.number().int().min(0).max(3),
});

export interface ApiConfig {
  /** Same-origin browser proxy prefix, e.g. `/api/v1`; never a secret. */
  baseUrl: string;
  readTimeoutMs: number;
  submitTimeoutMs: number;
  maxReadRetries: number;
}

export const apiConfig: ApiConfig = ApiConfigSchema.parse({
  baseUrl: process.env.NEXT_PUBLIC_API_BASE_URL ?? "/api/v1",
  readTimeoutMs: Number(process.env.NEXT_PUBLIC_API_READ_TIMEOUT_MS ?? "10000"),
  submitTimeoutMs: Number(
    process.env.NEXT_PUBLIC_API_SUBMIT_TIMEOUT_MS ?? "15000",
  ),
  maxReadRetries: Number(process.env.NEXT_PUBLIC_API_READ_RETRIES ?? "2"),
});

export function validateApiBaseUrl(baseUrl: string, origin: string): URL {
  if (baseUrl.startsWith("//") || baseUrl.includes("\\")) {
    throw new Error("API base must be a same-origin path or URL.");
  }
  const resolved = new URL(baseUrl, origin);
  if (resolved.origin !== new URL(origin).origin) {
    throw new Error(
      "Direct cross-origin API credentials are unsupported; configure a trusted same-origin proxy.",
    );
  }
  resolved.pathname = `${resolved.pathname.replace(/\/+$/, "")}/`;
  resolved.search = "";
  resolved.hash = "";
  return resolved;
}
