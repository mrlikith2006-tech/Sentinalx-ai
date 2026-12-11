import { z } from "zod";
import { authenticatedFetch } from "@/services/authenticated-fetch";
import type { ApiResult, CollectionParams, Provenance } from "@/types/api";
import { ApiError } from "@/lib/api/api-error";
import {
  apiConfig,
  validateApiBaseUrl,
  type ApiConfig,
} from "@/lib/api/config";
import { CollectionParamsSchema, envelopeSchema } from "@/lib/api/schemas";

export type ApiTransport = (
  input: RequestInfo | URL,
  init?: RequestInit,
) => Promise<Response>;

export interface ApiRequestOptions {
  method?: "GET" | "POST";
  query?: CollectionParams;
  signal?: AbortSignal;
  timeoutMs?: number;
}

export interface ApiClientOptions {
  config?: ApiConfig;
  transport?: ApiTransport;
  source?: Provenance;
  origin?: () => string;
  now?: () => Date;
}

function makeRequestId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function")
    return crypto.randomUUID();
  if (
    typeof crypto !== "undefined" &&
    typeof crypto.getRandomValues === "function"
  ) {
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    const hex = [...bytes]
      .map((value) => value.toString(16).padStart(2, "0"))
      .join("");
    return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
  }
  const bytes = Array.from({ length: 16 }, () =>
    Math.floor(Math.random() * 256),
  );
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = bytes
    .map((value) => value.toString(16).padStart(2, "0"))
    .join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

export function buildApiUrl(
  baseUrl: string,
  path: string,
  query: CollectionParams | undefined,
  origin: string,
): URL {
  const base = validateApiBaseUrl(baseUrl, origin);
  const normalizedPath = path.replace(/^\/+/, "");
  const url = new URL(normalizedPath, base);
  if (url.origin !== base.origin || !url.pathname.startsWith(base.pathname)) {
    throw new Error("API path must remain beneath the configured API prefix.");
  }
  const parsed = CollectionParamsSchema.safeParse(query ?? {});
  if (!parsed.success) {
    throw new ApiError({
      kind: "request-validation",
      code: "invalid_query",
      method: "GET",
      message: "Collection query parameters do not match the API contract.",
    });
  }
  for (const [key, value] of Object.entries(parsed.data)) {
    if (value !== undefined) url.searchParams.set(key, String(value));
  }
  return url;
}

function errorFromResponse(
  response: Response,
  method: string,
  fallbackRequestId: string,
  payload?: unknown,
): ApiError {
  const parsed = z
    .object({
      error: z.object({
        code: z.literal("dependency_unavailable").optional().catch(undefined),
        request_id: z.string().uuid().optional(),
        retryable: z.boolean().optional(),
      }),
    })
    .safeParse(payload);
  const detail = parsed.success ? parsed.data.error : undefined;
  return new ApiError({
    kind: "http",
    status: response.status,
    code: detail?.code ?? `http_${response.status}`,
    message: `The API returned HTTP ${response.status}.`,
    method,
    requestId:
      detail?.request_id ?? responseRequestId(response, fallbackRequestId),
    retryable:
      method === "GET" &&
      detail?.retryable === true &&
      [429, 500, 502, 503, 504].includes(response.status),
  });
}

function responseRequestId(response: Response, fallback: string): string {
  const id = z.uuid().safeParse(response.headers.get("X-Request-ID"));
  return id.success ? id.data : fallback;
}

export class ApiClient {
  private readonly config: ApiConfig;
  private readonly transport: ApiTransport;
  private readonly source: Provenance;
  private readonly origin: () => string;
  private readonly now: () => Date;

  constructor(options: ApiClientOptions = {}) {
    this.config = options.config ?? apiConfig;
    this.transport = options.transport ?? authenticatedFetch;
    this.source = options.source ?? "live";
    this.origin =
      options.origin ??
      (() => {
        if (typeof window === "undefined")
          throw new Error(
            "Browser API client requires a same-origin application context.",
          );
        return window.location.origin;
      });
    this.now = options.now ?? (() => new Date());
  }

  get<T>(
    path: string,
    responseSchema: z.ZodType<T>,
    options: Omit<ApiRequestOptions, "method"> = {},
  ): Promise<ApiResult<T>> {
    return this.request(path, responseSchema, { ...options, method: "GET" });
  }

  post<T, Body>(
    path: string,
    body: Body,
    requestSchema: z.ZodType<Body>,
    responseSchema: z.ZodType<T>,
    options: Omit<ApiRequestOptions, "method" | "query"> = {},
  ): Promise<ApiResult<T>> {
    return this.request(
      path,
      responseSchema,
      { ...options, method: "POST" },
      body,
      requestSchema,
    );
  }

  private async request<T, Body = never>(
    path: string,
    responseSchema: z.ZodType<T>,
    options: ApiRequestOptions,
    body?: Body,
    requestSchema?: z.ZodType<Body>,
  ): Promise<ApiResult<T>> {
    const method = options.method ?? "GET";
    const requestId = makeRequestId();
    let url: URL;
    try {
      url = buildApiUrl(
        this.config.baseUrl,
        path,
        options.query,
        this.origin(),
      );
    } catch (error) {
      if (error instanceof ApiError) throw error;
      throw new ApiError({
        kind: "configuration",
        code: "invalid_api_configuration",
        message: "API endpoint configuration is invalid.",
        method,
        cause: error,
      });
    }

    let serializedBody: string | undefined;
    if (method === "POST") {
      if (!requestSchema) {
        throw new ApiError({
          kind: "configuration",
          code: "missing_request_schema",
          message: "A runtime request schema is required for this operation.",
          method,
        });
      }
      const result = requestSchema.safeParse(body);
      if (!result.success) {
        throw new ApiError({
          kind: "request-validation",
          code: "invalid_request_body",
          message: "Request body does not match the API contract.",
          method,
        });
      }
      try {
        serializedBody = JSON.stringify(result.data);
      } catch (error) {
        throw new ApiError({
          kind: "request-validation",
          code: "request_not_serializable",
          message: "Request body could not be serialized.",
          method,
          cause: error,
        });
      }
    }

    const controller = new AbortController();
    const timeoutMs =
      options.timeoutMs ??
      (method === "GET"
        ? this.config.readTimeoutMs
        : this.config.submitTimeoutMs);
    let timedOut = false;
    const timer = setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, timeoutMs);
    const relayAbort = () => controller.abort(options.signal?.reason);
    if (options.signal?.aborted) {
      clearTimeout(timer);
      throw new ApiError({
        kind: "cancelled",
        code: "request_cancelled",
        method,
        message: "The request was cancelled before it was sent.",
      });
    } else
      options.signal?.addEventListener("abort", relayAbort, { once: true });

    try {
      const response = await this.transport(url, {
        method,
        signal: controller.signal,
        cache: "no-store",
        headers: {
          Accept: "application/json",
          "X-Request-ID": requestId,
          ...(serializedBody !== undefined
            ? { "Content-Type": "application/json" }
            : {}),
        },
        ...(serializedBody !== undefined ? { body: serializedBody } : {}),
      });

      let payload: unknown;
      try {
        payload = await response.json();
      } catch {
        controller.signal.throwIfAborted();
        if (!response.ok) throw errorFromResponse(response, method, requestId);
        throw new ApiError({
          kind: "response-validation",
          code: "invalid_json",
          method,
          requestId: responseRequestId(response, requestId),
          message: "The API response was not valid JSON.",
        });
      }
      controller.signal.throwIfAborted();
      if (!response.ok)
        throw errorFromResponse(response, method, requestId, payload);

      const parsed = envelopeSchema(responseSchema).safeParse(payload);
      if (!parsed.success) {
        throw new ApiError({
          kind: "response-validation",
          code: "response_schema_mismatch",
          method,
          requestId: responseRequestId(response, requestId),
          message: "The API response does not match the published contract.",
        });
      }
      return {
        data: parsed.data.data,
        requestId: parsed.data.request_id,
        receivedAt: this.now().toISOString(),
        source: this.source,
      };
    } catch (error) {
      if (error instanceof ApiError) throw error;
      if (options.signal?.aborted && !timedOut) {
        throw new ApiError({
          kind: "cancelled",
          code: "request_cancelled",
          method,
          message: "The request was cancelled.",
          cause: error,
        });
      }
      if (timedOut) {
        throw new ApiError({
          kind: "timeout",
          code: "request_timeout",
          method,
          requestId,
          retryable: method === "GET",
          message: "The API request exceeded its deadline.",
          cause: error,
        });
      }
      throw new ApiError({
        kind: "network",
        code: "network_unavailable",
        method,
        requestId,
        retryable: method === "GET",
        message: "The API service could not be reached.",
        cause: error,
      });
    } finally {
      clearTimeout(timer);
      options.signal?.removeEventListener("abort", relayAbort);
    }
  }
}

export const apiClient = new ApiClient();
