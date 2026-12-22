import { connection, type NextRequest, NextResponse } from "next/server";
import * as oidc from "openid-client";

import { safeReturnTo } from "@/lib/auth/config";
import {
  authConfig,
  cookieOptions,
  loginCookieName,
  oidcConfiguration,
  saveLoginTransaction,
} from "@/lib/auth/session";

/** Start sign-in: Authorization Code flow with PKCE (S256), state and nonce. */
export async function GET(request: NextRequest) {
  await connection(); // per request, never prerendered at build time
  const config = authConfig();
  const codeVerifier = oidc.randomPKCECodeVerifier();
  const state = oidc.randomState();
  const nonce = oidc.randomNonce();
  const returnTo = safeReturnTo(request.nextUrl.searchParams.get("returnTo"));
  const txId = await saveLoginTransaction({ state, nonce, codeVerifier, returnTo });

  const target = oidc.buildAuthorizationUrl(await oidcConfiguration(), {
    redirect_uri: new URL("/auth/callback", config.baseUrl).href,
    scope: "openid email profile",
    code_challenge: await oidc.calculatePKCECodeChallenge(codeVerifier),
    code_challenge_method: "S256",
    state,
    nonce,
  });
  const response = NextResponse.redirect(target, 303);
  response.headers.set("Cache-Control", "no-store");
  response.cookies.set(loginCookieName(), txId, cookieOptions(600));
  return response;
}
