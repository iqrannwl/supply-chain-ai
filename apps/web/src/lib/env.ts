import "server-only";

/**
 * Server-side environment, validated on first use. Never import this from client components:
 * the API base URL and (later) auth secrets must stay on the server (ADR-0013).
 */
export interface ServerEnv {
  apiBaseUrl: string;
}

let cached: ServerEnv | undefined;

export function parseServerEnv(source: Record<string, string | undefined>): ServerEnv {
  const raw = source.SCAI_API_BASE_URL ?? "http://127.0.0.1:8000";
  let url: URL;
  try {
    url = new URL(raw);
  } catch {
    throw new Error(`SCAI_API_BASE_URL is not a valid URL: ${raw}`);
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    throw new Error("SCAI_API_BASE_URL must use http or https");
  }
  return { apiBaseUrl: url.origin };
}

export function serverEnv(): ServerEnv {
  cached ??= parseServerEnv(process.env);
  return cached;
}
