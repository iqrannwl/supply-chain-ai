/**
 * Sign-in settings for the web BFF (ADR-0013). Pure parsing, so it can be unit tested; the
 * server-only accessor lives in ./server-config.ts.
 */
export interface AuthConfig {
  /** Public origin of this app, e.g. https://app.example.com (redirect and logout targets). */
  baseUrl: URL;
  /** Issuer exactly as it appears in tokens. */
  issuer: string;
  /** Where to fetch OIDC metadata from; differs from the issuer only inside Docker. */
  discoveryUrl: URL;
  clientId: string;
  clientSecret: string;
  sessionRedisUrl: string;
  /** https → Secure + __Host- cookies. */
  secureCookies: boolean;
  /** Plain http to the identity provider is allowed only for local development. */
  allowInsecureIdp: boolean;
}

function url(name: string, raw: string | undefined): URL {
  if (!raw) throw new Error(`${name} is required`);
  try {
    const parsed = new URL(raw);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") throw new Error();
    return parsed;
  } catch {
    throw new Error(`${name} must be an http(s) URL`);
  }
}

function required(name: string, raw: string | undefined): string {
  if (!raw) throw new Error(`${name} is required`);
  return raw;
}

export function parseAuthConfig(env: Record<string, string | undefined>): AuthConfig {
  const baseUrl = url("SCAI_WEB_BASE_URL", env.SCAI_WEB_BASE_URL);
  const issuer = url("SCAI_OIDC_ISSUER", env.SCAI_OIDC_ISSUER);
  const discoveryUrl = url(
    "SCAI_OIDC_DISCOVERY_URL",
    env.SCAI_OIDC_DISCOVERY_URL ?? env.SCAI_OIDC_ISSUER,
  );
  const deployed = env.SCAI_ENVIRONMENT === "staging" || env.SCAI_ENVIRONMENT === "production";
  if (deployed && (baseUrl.protocol !== "https:" || issuer.protocol !== "https:")) {
    throw new Error("SCAI_WEB_BASE_URL and SCAI_OIDC_ISSUER must use https when deployed");
  }
  const clientSecret = required("SCAI_OIDC_CLIENT_SECRET", env.SCAI_OIDC_CLIENT_SECRET);
  if (clientSecret.length < 16) throw new Error("SCAI_OIDC_CLIENT_SECRET is too short");
  return {
    baseUrl: new URL(baseUrl.origin),
    issuer: issuer.href.replace(/\/$/, ""),
    discoveryUrl,
    clientId: required("SCAI_OIDC_CLIENT_ID", env.SCAI_OIDC_CLIENT_ID),
    clientSecret,
    sessionRedisUrl: required("SCAI_SESSION_REDIS_URL", env.SCAI_SESSION_REDIS_URL),
    secureCookies: baseUrl.protocol === "https:",
    allowInsecureIdp: !deployed,
  };
}

/** Same-origin check for state-changing POSTs (logout): CSRF defence alongside SameSite=Lax. */
export function isSameOrigin(baseUrl: URL, origin: string | null, fetchSite: string | null) {
  if (origin !== null) return origin === baseUrl.origin;
  return fetchSite === "same-origin";
}

/** Only relative, same-app paths are accepted as post-login destinations (no open redirect). */
export function safeReturnTo(value: string | null): string {
  if (!value || !value.startsWith("/") || value.startsWith("//") || value.includes("\\")) {
    return "/";
  }
  return value;
}
