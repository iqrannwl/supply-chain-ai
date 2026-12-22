import "server-only";

import { createApiClient } from "@scai/api-client";

import { serverEnv } from "./env";

/** Typed API client for server components and route handlers. Auth is added in Prompt 9. */
export function apiClient() {
  return createApiClient({ baseUrl: serverEnv().apiBaseUrl });
}

export type ApiStatus = { reachable: true; release: string } | { reachable: false };

export async function getApiStatus(): Promise<ApiStatus> {
  try {
    const { data } = await apiClient().GET("/healthz", { signal: AbortSignal.timeout(2000) });
    return data ? { reachable: true, release: data.release } : { reachable: false };
  } catch {
    return { reachable: false };
  }
}
