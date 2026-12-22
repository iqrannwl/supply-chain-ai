import { type NextRequest, NextResponse } from "next/server";
import * as oidc from "openid-client";

import { isSameOrigin } from "@/lib/auth/config";
import { apiClient } from "@/lib/api";
import {
  authConfig,
  deleteSession,
  oidcConfiguration,
  sessionCookieName,
} from "@/lib/auth/session";

/**
 * Sign out (POST only, same origin). `?everywhere=1` first asks the API to revoke every session of
 * this member, so tokens held by other browsers stop working too.
 */
export async function POST(request: NextRequest) {
  const config = authConfig();
  if (
    !isSameOrigin(
      config.baseUrl,
      request.headers.get("origin"),
      request.headers.get("sec-fetch-site"),
    )
  ) {
    return new NextResponse("Forbidden", { status: 403 });
  }
  const sessionId = request.cookies.get(sessionCookieName())?.value;
  const everywhere = request.nextUrl.searchParams.get("everywhere") === "1";

  let idToken: string | undefined;
  if (sessionId) {
    if (everywhere) {
      // Uses the still-valid session before it is deleted.
      await apiClient()
        .POST("/api/v1/me:revoke-sessions")
        .catch(() => undefined);
    }
    idToken = (await deleteSession(sessionId))?.idToken;
  }

  let target = new URL("/", config.baseUrl);
  if (idToken) {
    try {
      target = oidc.buildEndSessionUrl(await oidcConfiguration(), {
        id_token_hint: idToken,
        post_logout_redirect_uri: new URL("/", config.baseUrl).href,
      });
    } catch {
      // IdP unreachable: the local session is gone anyway.
    }
  }
  const response = NextResponse.redirect(target, 303);
  response.headers.set("Cache-Control", "no-store");
  response.cookies.delete(sessionCookieName());
  return response;
}
