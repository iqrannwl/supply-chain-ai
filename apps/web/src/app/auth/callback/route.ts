import { connection, type NextRequest, NextResponse } from "next/server";
import * as oidc from "openid-client";

import {
  authConfig,
  consumeLoginTransaction,
  cookieOptions,
  createSession,
  loginCookieName,
  oidcConfiguration,
  sessionCookieName,
  sessionFromTokens,
} from "@/lib/auth/session";

const SESSION_COOKIE_MAX_AGE = 10 * 60 * 60;

function failed(reason: string): NextResponse {
  // The reason is logged server-side only; the browser sees a generic message.
  console.warn(`sign-in failed: ${reason}`);
  const response = NextResponse.redirect(new URL("/?signin=failed", authConfig().baseUrl), 303);
  response.cookies.delete(loginCookieName());
  return response;
}

/** Finish sign-in: exchange the code (checking state, nonce and PKCE), then start a session. */
export async function GET(request: NextRequest) {
  await connection(); // per request, never prerendered at build time
  const config = authConfig();
  const txId = request.cookies.get(loginCookieName())?.value;
  if (!txId) return failed("no login transaction cookie");
  const tx = await consumeLoginTransaction(txId);
  if (!tx) return failed("login transaction expired or already used");

  // The URL the IdP redirected to, rebuilt on the public origin (the server may sit behind a proxy).
  const currentUrl = new URL(`/auth/callback${request.nextUrl.search}`, config.baseUrl);
  let tokens;
  try {
    tokens = await oidc.authorizationCodeGrant(await oidcConfiguration(), currentUrl, {
      pkceCodeVerifier: tx.codeVerifier,
      expectedState: tx.state,
      expectedNonce: tx.nonce,
      idTokenExpected: true,
    });
  } catch (error) {
    return failed(error instanceof Error ? error.name : "token exchange error");
  }

  const sessionId = await createSession(sessionFromTokens(tokens));
  const response = NextResponse.redirect(new URL(tx.returnTo, config.baseUrl), 303);
  response.headers.set("Cache-Control", "no-store");
  response.cookies.delete(loginCookieName());
  response.cookies.set(sessionCookieName(), sessionId, cookieOptions(SESSION_COOKIE_MAX_AGE));
  return response;
}
