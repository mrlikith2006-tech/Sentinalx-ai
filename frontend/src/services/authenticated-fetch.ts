let sessionRequests = new AbortController();
let verifiedSession = false;

/** Invalidate responses from all protected browser transports at a session boundary. */
export function setAuthenticatedRequestScope(active: boolean): void {
  sessionRequests.abort();
  sessionRequests = new AbortController();
  verifiedSession = active;
}

export function authenticatedRequestSignal(): AbortSignal {
  return sessionRequests.signal;
}

/** Browser requests carry only same-origin HttpOnly cookies; no token is read or cached. */
export async function authenticatedFetch(
  input: RequestInfo | URL,
  init: RequestInit = {},
  fetcher: typeof fetch = fetch,
  options: { notifyForbidden?: boolean } = {},
): Promise<Response> {
  if (typeof window === "undefined") {
    throw new Error(
      "authenticatedFetch is a browser-only same-origin transport.",
    );
  }
  if (!verifiedSession)
    throw new Error(
      "A verified server session is required for protected requests.",
    );
  const target = new URL(
    typeof input === "string"
      ? input
      : input instanceof URL
        ? input.toString()
        : input.url,
    window.location.origin,
  );
  if (
    target.origin !== window.location.origin ||
    target.username ||
    target.password ||
    target.hash
  ) {
    throw new Error(
      "Authenticated browser requests must use the same-origin backend proxy.",
    );
  }

  const scope = sessionRequests.signal;
  const signal = init.signal ? AbortSignal.any([scope, init.signal]) : scope;
  signal.throwIfAborted();
  const headers = new Headers(init.headers);
  if (headers.has("Authorization") || headers.has("Proxy-Authorization")) {
    throw new Error("Authenticated browser requests use the session cookie.");
  }
  if ((init.method ?? "GET").toUpperCase() === "POST") {
    if (
      headers.has("Content-Type") &&
      headers.get("Content-Type") !== "application/json"
    ) {
      throw new Error("Protected POST requests require JSON.");
    }
    headers.set("Content-Type", "application/json");
  }
  const response = await fetcher(target.toString(), {
    ...init,
    headers,
    signal,
    mode: "same-origin",
    redirect: "error",
    credentials: "same-origin",
    cache: "no-store",
  });
  signal.throwIfAborted();
  if (
    response.status === 401 ||
    (response.status === 403 && options.notifyForbidden !== false)
  ) {
    window.dispatchEvent(
      new CustomEvent("sentinel:auth-response", {
        detail: { status: response.status },
      }),
    );
  }
  return response;
}
