import { ApiClient } from "@/lib/api/client";
import { authenticatedFetch } from "./authenticated-fetch";
import { createGatewayServices } from "./gateway-api";

const gateway = createGatewayServices(
  new ApiClient({
    // These operations have separate permissions. Keep a 403 local to its section.
    transport: (input, init) =>
      authenticatedFetch(input, init, fetch, { notifyForbidden: false }),
  }),
);

export const settingsMetadataApi = {
  settings: gateway.settings.get,
  models: gateway.models.list,
  policies: gateway.policies.list,
};
