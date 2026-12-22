import { connection } from "next/server";

/** Liveness probe for the web container. Runs per request, never prerendered. */
export async function GET() {
  await connection();
  return Response.json(
    { status: "ok", service: "web" },
    { headers: { "Cache-Control": "no-store" } },
  );
}
