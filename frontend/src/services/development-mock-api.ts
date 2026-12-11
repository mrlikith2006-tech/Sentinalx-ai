import { ApiError } from "@/lib/api/api-error";
import { apiConfig } from "@/lib/api/config";
import { ApiClient } from "@/lib/api/client";

const COLLECTION_PATHS = new Set([
  "/agents",
  "/sessions",
  "/security/assessments",
  "/risk/assessments",
  "/events",
  "/approvals",
  "/policies",
  "/audit",
  "/models",
  "/experiments",
  "/benchmarks",
]);

/** Explicit, development-only adapter. It returns empty, labelled collections and never synthetic findings. */
export function createDevelopmentMockApiClient(): ApiClient {
  if (
    process.env.NODE_ENV !== "development" ||
    process.env.NEXT_PUBLIC_ENABLE_API_MOCKS !== "true"
  ) {
    throw new ApiError({
      kind: "configuration",
      code: "development_mocks_disabled",
      method: "GET",
      message: "Development API mocks are disabled.",
    });
  }
  return new ApiClient({
    config: apiConfig,
    source: "development-mock",
    transport: async (input, init) => {
      const url = new URL(String(input), "http://sentinel.local");
      const collectionPath = url.pathname.replace(/^\/api\/v1/, "");
      if (init?.method !== "GET" || !COLLECTION_PATHS.has(collectionPath)) {
        return Response.json(
          {
            error: {
              code: "mock_operation_unavailable",
              message:
                "This development adapter only provides empty collection previews.",
              retryable: false,
            },
          },
          { status: 501 },
        );
      }
      const requestId =
        new Headers(init?.headers).get("X-Request-ID") ??
        "00000000-0000-4000-8000-000000000000";
      return Response.json(
        {
          data: {
            items: [],
            offset: Number(url.searchParams.get("offset") ?? 0),
            limit: Number(url.searchParams.get("limit") ?? 25),
            has_more: false,
          },
          request_id: requestId,
        },
        { headers: { "X-Request-ID": requestId } },
      );
    },
    origin: () => "http://sentinel.local",
  });
}
