import Link from "next/link";
import { connection } from "next/server";
import { Suspense } from "react";

import { cn } from "@scai/ui";

import { apiClient, getApiStatus } from "@/lib/api";
import { currentSession } from "@/lib/auth/session";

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

function scopeLabel(scope: { type: string; id?: string | null }) {
  return scope.type === "tenant" ? "whole tenant" : `${scope.type.replace("_", " ")} ${scope.id}`;
}

async function Account() {
  await connection();
  const session = await currentSession();
  if (!session) {
    return (
      <div className="flex flex-col items-start gap-3">
        <p className="text-zinc-600 dark:text-zinc-400">You are not signed in.</p>
        <a
          href="/auth/login"
          className="rounded-md bg-zinc-900 px-4 py-2 text-sm font-medium text-white dark:bg-zinc-100 dark:text-zinc-900"
        >
          Sign in
        </a>
      </div>
    );
  }

  const { data: me, response } = await apiClient().GET("/api/v1/me");
  if (!me) {
    return (
      <div className="flex flex-col items-start gap-3">
        <p className="text-amber-800 dark:text-amber-200">
          {response.status === 401
            ? "Your sign-in is not linked to an active membership in SupplyChain AI."
            : "Your account could not be loaded. Try again shortly."}
        </p>
        <SignOut />
      </div>
    );
  }
  return (
    <div className="flex flex-col gap-4">
      <div>
        <p className="text-lg font-medium">{me.user.display_name}</p>
        <p className="text-sm text-zinc-600 dark:text-zinc-400">
          {me.user.email} · {me.tenant.name}
        </p>
      </div>
      <div>
        <h2 className="text-sm font-semibold uppercase tracking-wide text-zinc-500">Roles</h2>
        <ul className="mt-1 text-sm">
          {me.roles.map((grant) => (
            <li key={`${grant.role}-${grant.scope.type}-${grant.scope.id ?? ""}`}>
              {grant.role} — {scopeLabel(grant.scope)}
            </li>
          ))}
        </ul>
      </div>
      <div>
        <Link
          href="/catalog/products"
          className="rounded-md bg-zinc-900 px-4 py-2 text-sm font-medium text-white dark:bg-zinc-100 dark:text-zinc-900"
        >
          Open the product catalog
        </Link>
      </div>
      <SignOut />
    </div>
  );
}

function SignOut() {
  return (
    <div className="flex gap-3">
      <form action="/auth/logout" method="post">
        <button className="rounded-md border border-zinc-300 px-4 py-2 text-sm dark:border-zinc-700">
          Sign out
        </button>
      </form>
      <form action="/auth/logout?everywhere=1" method="post">
        <button className="rounded-md border border-zinc-300 px-4 py-2 text-sm dark:border-zinc-700">
          Sign out everywhere
        </button>
      </form>
    </div>
  );
}

export default function Home() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-6 px-6 py-24">
      <h1 className="text-3xl font-semibold tracking-tight">SupplyChain AI</h1>
      <Suspense fallback={<span className="text-sm text-zinc-500">Loading account…</span>}>
        <Account />
      </Suspense>
      <Suspense fallback={<span className="text-sm text-zinc-500">Checking API…</span>}>
        <ApiStatusBadge />
      </Suspense>
    </main>
  );
}
