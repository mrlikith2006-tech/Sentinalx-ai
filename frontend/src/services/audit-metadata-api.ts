import { ApiClient } from "@/lib/api/client";
import { authenticatedFetch } from "./authenticated-fetch";
import { createGatewayServices } from "./gateway-api";

// A denial on an audit or related collection applies to that operation.
// The same-origin transport still reports an expired session on HTTP 401.
const client = new ApiClient({
  transport: (input, init) =>
    authenticatedFetch(input, init, fetch, { notifyForbidden: false }),
});
const gateway = createGatewayServices(client);

export const auditMetadataApi = {
  audit: gateway.audit,
  events: gateway.events,
  approvals: gateway.approvals,
};
