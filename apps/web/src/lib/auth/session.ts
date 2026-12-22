import "server-only";

import { randomBytes } from "node:crypto";

import { cookies } from "next/headers";
import * as oidc from "openid-client";
import { createClient } from "redis";

import { type AuthConfig, parseAuthConfig } from "./config";

/**
 * Server-side sessions (ADR-0013): tokens live in Redis; the browser holds only an opaque,
 * httpOnly session id. Keys use the `web:` prefix, the only keys the scai_web Redis user may touch.
 */

const SESSION_TTL_SECONDS = 10 * 60 * 60; // matches the IdP's maximum SSO session
const LOGIN_TTL_SECONDS = 10 * 60;
const REFRESH_MARGIN_MS = 30_000;

export interface Session {
  subject: string;
  accessToken: string;
  accessExpiresAt: number;
  refreshToken?: string;
  idToken?: string;
  createdAt: number;
}

export interface LoginTransaction {
  state: string;
  nonce: string;
  codeVerifier: string;
  returnTo: string;
}

let configCache: AuthConfig | undefined;
export function authConfig(): AuthConfig {
  configCache ??= parseAuthConfig(process.env);
  return configCache;
}

export function sessionCookieName(): string {
  return authConfig().secureCookies ? "__Host-scai_session" : "scai_session";
}
export function loginCookieName(): string {
  return authConfig().secureCookies ? "__Host-scai_login" : "scai_login";
}
export function cookieOptions(maxAge: number) {
  return {
    httpOnly: true,
    secure: authConfig().secureCookies,
    sameSite: "lax" as const,
    path: "/",
    maxAge,
  };
}

// ---- identity provider ------------------------------------------------------------------------

let oidcCache: Promise<oidc.Configuration> | undefined;

async function loadOidc(): Promise<oidc.Configuration> {
  const config = authConfig();
  const wellKnown = new URL(
    `${config.discoveryUrl.pathname.replace(/\/$/, "")}/.well-known/openid-configuration`,
    config.discoveryUrl,
  );
  const response = await fetch(wellKnown, { signal: AbortSignal.timeout(5000) });
  if (!response.ok) throw new Error(`OIDC discovery failed: HTTP ${response.status}`);
  const metadata = (await response.json()) as oidc.ServerMetadata;
  // Discovery may be fetched over an internal address; the issuer must still be the public one.
  if (metadata.issuer !== config.issuer) {
    throw new Error("OIDC discovery returned an unexpected issuer");
  }
  const configuration = new oidc.Configuration(metadata, config.clientId, config.clientSecret);
  if (config.allowInsecureIdp && config.discoveryUrl.protocol === "http:") {
    oidc.allowInsecureRequests(configuration);
  }
  return configuration;
}

export function oidcConfiguration(): Promise<oidc.Configuration> {
  oidcCache ??= loadOidc().catch((error: unknown) => {
    oidcCache = undefined; // retry discovery on the next request
    throw error;
  });
  return oidcCache;
}

// ---- storage ----------------------------------------------------------------------------------

function connectRedis() {
  const client = createClient({ url: authConfig().sessionRedisUrl });
  client.on("error", () => {
    // Connection errors surface on the next command; never log the URL (it has a password).
  });
  return client.connect();
}

let redisCache: ReturnType<typeof connectRedis> | undefined;

function redis(): ReturnType<typeof connectRedis> {
  if (!redisCache) {
    redisCache = connectRedis().catch((error: unknown) => {
      redisCache = undefined;
      throw error;
    });
  }
  return redisCache;
}

function newId(): string {
  return randomBytes(32).toString("base64url");
}

async function put(key: string, value: unknown, ttl: number) {
  await (await redis()).set(key, JSON.stringify(value), { EX: ttl });
}

async function take<T>(key: string): Promise<T | undefined> {
  const raw = await (await redis()).get(key);
  return raw ? (JSON.parse(raw) as T) : undefined;
}

export async function saveLoginTransaction(tx: LoginTransaction): Promise<string> {
  const id = newId();
  await put(`web:login:${id}`, tx, LOGIN_TTL_SECONDS);
  return id;
}

/** Single use: the transaction is deleted when read, so a callback cannot be replayed. */
export async function consumeLoginTransaction(id: string): Promise<LoginTransaction | undefined> {
  const raw = await (await redis()).getDel(`web:login:${id}`);
  return raw ? (JSON.parse(raw) as LoginTransaction) : undefined;
}

export async function createSession(session: Session): Promise<string> {
  const id = newId();
  await put(`web:sess:${id}`, session, SESSION_TTL_SECONDS);
  return id;
}

export async function deleteSession(id: string): Promise<Session | undefined> {
  const raw = await (await redis()).getDel(`web:sess:${id}`);
  return raw ? (JSON.parse(raw) as Session) : undefined;
}

export function sessionFromTokens(
  tokens: oidc.TokenEndpointResponse & oidc.TokenEndpointResponseHelpers,
  previous?: Session,
): Session {
  const subject = tokens.claims()?.sub ?? previous?.subject;
  if (!subject) throw new Error("token response has no subject");
  return {
    subject,
    accessToken: tokens.access_token,
    accessExpiresAt: Date.now() + (tokens.expiresIn() ?? 60) * 1000,
    refreshToken: tokens.refresh_token ?? previous?.refreshToken,
    idToken: tokens.id_token ?? previous?.idToken,
    createdAt: previous?.createdAt ?? Date.now(),
  };
}

// ---- current request --------------------------------------------------------------------------

const refreshing = new Map<string, Promise<Session | undefined>>();

async function refresh(id: string, session: Session): Promise<Session | undefined> {
  if (!session.refreshToken) return undefined;
  try {
    const tokens = await oidc.refreshTokenGrant(await oidcConfiguration(), session.refreshToken);
    const next = sessionFromTokens(tokens, session);
    const ageSeconds = Math.floor((Date.now() - session.createdAt) / 1000);
    await put(`web:sess:${id}`, next, Math.max(1, SESSION_TTL_SECONDS - ageSeconds));
    return next;
  } catch {
    await (await redis()).del(`web:sess:${id}`); // refresh refused: the session is over
    return undefined;
  }
}

/** The signed-in user's session for this request, refreshing the access token when needed. */
export async function currentSession(): Promise<Session | undefined> {
  const id = (await cookies()).get(sessionCookieName())?.value;
  if (!id || !/^[A-Za-z0-9_-]{43}$/.test(id)) return undefined;
  const session = await take<Session>(`web:sess:${id}`);
  if (!session) return undefined;
  if (session.accessExpiresAt - REFRESH_MARGIN_MS > Date.now()) return session;
  let pending = refreshing.get(id);
  if (!pending) {
    pending = refresh(id, session).finally(() => refreshing.delete(id));
    refreshing.set(id, pending);
  }
  return pending;
}

export async function currentAccessToken(): Promise<string | undefined> {
  return (await currentSession())?.accessToken;
}
