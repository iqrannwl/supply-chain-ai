import "server-only";

import { createApiClient } from "@scai/api-client";

import { currentAccessToken } from "./auth/session";
import { serverEnv } from "./env";

/**
 * Typed API client for server components and route handlers. It sends the signed-in user's access
 * token from the server-side session; the browser never sees it (ADR-0013).
 */
export function apiClient() {
  return createApiClient({
    baseUrl: serverEnv().apiBaseUrl,
    getAccessToken: currentAccessToken,
    requestSource: "web",
  });
}

export type ApiStatus = { reachable: true; release: string } | { reachable: false };

export async function getApiStatus(): Promise<ApiStatus> {
  try {
    const { data } = await createApiClient({ baseUrl: serverEnv().apiBaseUrl }).GET("/healthz", {
      signal: AbortSignal.timeout(2000),
    });
    return data ? { reachable: true, release: data.release } : { reachable: false };
  } catch {
    return { reachable: false };
  }
}
