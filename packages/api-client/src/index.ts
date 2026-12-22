import createClient from "openapi-fetch";

import type { paths } from "./schema";

export type { components, paths } from "./schema";

export interface ApiClientOptions {
  baseUrl: string;
  /** Returns the caller's access token. Called on the server only; never ship tokens to browsers. */
  getAccessToken?: () => Promise<string | undefined>;
  correlationId?: string;
}

/** Create a typed client for the internal API (`/api/v1` and health endpoints). */
export function createApiClient(options: ApiClientOptions) {
  const client = createClient<paths>({ baseUrl: options.baseUrl });
  client.use({
    async onRequest({ request }) {
      const token = await options.getAccessToken?.();
      if (token) request.headers.set("Authorization", `Bearer ${token}`);
      if (options.correlationId) request.headers.set("X-Correlation-Id", options.correlationId);
      return request;
    },
  });
  return client;
}
