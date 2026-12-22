import { describe, expect, it } from "vitest";

import { isSameOrigin, parseAuthConfig, safeReturnTo } from "./config";

const env = {
  SCAI_WEB_BASE_URL: "http://localhost:3000/",
  SCAI_OIDC_ISSUER: "http://localhost:58080/realms/scai",
  SCAI_OIDC_CLIENT_ID: "scai-web",
  SCAI_OIDC_CLIENT_SECRET: "0123456789abcdef0123",
  SCAI_SESSION_REDIS_URL: "redis://scai_web:pw@127.0.0.1:56379/0",
};

describe("parseAuthConfig", () => {
  it("parses local settings", () => {
    const config = parseAuthConfig(env);
    expect(config.baseUrl.origin).toBe("http://localhost:3000");
    expect(config.discoveryUrl.href).toBe("http://localhost:58080/realms/scai");
    expect(config.secureCookies).toBe(false);
    expect(config.allowInsecureIdp).toBe(true);
  });

  it("uses a separate discovery URL inside Docker", () => {
    const config = parseAuthConfig({
      ...env,
      SCAI_OIDC_DISCOVERY_URL: "http://keycloak:8080/realms/scai",
    });
    expect(config.issuer).toBe("http://localhost:58080/realms/scai");
    expect(config.discoveryUrl.host).toBe("keycloak:8080");
  });

  it("requires https when deployed", () => {
    expect(() => parseAuthConfig({ ...env, SCAI_ENVIRONMENT: "production" })).toThrow(/https/);
    const config = parseAuthConfig({
      ...env,
      SCAI_ENVIRONMENT: "production",
      SCAI_WEB_BASE_URL: "https://app.example.com",
      SCAI_OIDC_ISSUER: "https://id.example.com/realms/scai",
    });
    expect(config.secureCookies).toBe(true);
    expect(config.allowInsecureIdp).toBe(false);
  });

  it("rejects missing or weak settings", () => {
    expect(() => parseAuthConfig({ ...env, SCAI_OIDC_CLIENT_SECRET: "short" })).toThrow();
    expect(() => parseAuthConfig({ ...env, SCAI_OIDC_ISSUER: "ftp://x" })).toThrow();
    expect(() => parseAuthConfig({ ...env, SCAI_SESSION_REDIS_URL: undefined })).toThrow();
  });
});

describe("request guards", () => {
  const base = new URL("http://localhost:3000");

  it("accepts only same-origin POSTs", () => {
    expect(isSameOrigin(base, "http://localhost:3000", null)).toBe(true);
    expect(isSameOrigin(base, "https://evil.example", "cross-site")).toBe(false);
    expect(isSameOrigin(base, null, "same-origin")).toBe(true);
    expect(isSameOrigin(base, null, null)).toBe(false);
  });

  it("never redirects off-site after login", () => {
    expect(safeReturnTo("/purchase-orders?x=1")).toBe("/purchase-orders?x=1");
    for (const bad of ["https://evil.example", "//evil.example", "/\\evil.example", null, ""]) {
      expect(safeReturnTo(bad)).toBe("/");
    }
  });
});
