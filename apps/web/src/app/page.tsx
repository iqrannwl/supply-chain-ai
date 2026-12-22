import { connection } from "next/server";
import { Suspense } from "react";

import { cn } from "@scai/ui";

import { getApiStatus } from "@/lib/api";

async function ApiStatusBadge() {
  await connection();
  const status = await getApiStatus();
  return (
    <span
      className={cn(
        "rounded-full px-3 py-1 text-sm font-medium",
        status.reachable
          ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-900 dark:text-emerald-100"
          : "bg-amber-100 text-amber-900 dark:bg-amber-900 dark:text-amber-100",
      )}
    >
      {status.reachable ? `API reachable (${status.release})` : "API not reachable"}
    </span>
  );
}

export default function Home() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-6 px-6 py-24">
      <h1 className="text-3xl font-semibold tracking-tight">SupplyChain AI</h1>
      <p className="text-base text-zinc-600 dark:text-zinc-400">
        Application shell. Sign-in, tenant context and business modules are added in later build
        stages.
      </p>
      <Suspense fallback={<span className="text-sm text-zinc-500">Checking API…</span>}>
        <ApiStatusBadge />
      </Suspense>
    </main>
  );
}
