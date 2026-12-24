import { buttonVariants, Input, Select, Table, TD, TH, THead, TRow } from "@scai/ui";
import Link from "next/link";
import { connection } from "next/server";
import { Suspense } from "react";

import { StatusBadge } from "@/components/status-badge";
import { apiClient } from "@/lib/api";
import { requireSession } from "@/lib/catalog";
import { canCreateWarehouses, permissionScopes, WAREHOUSE_STATUSES } from "@/lib/warehouses";

type Search = Record<string, string | string[] | undefined>;

function one(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value || undefined;
}

async function WarehouseList({ searchParams }: { searchParams: Promise<Search> }) {
  await connection();
  const search = await searchParams;
  await requireSession("/warehouses");
  const q = one(search.q);
  const status = one(search.status) as (typeof WAREHOUSE_STATUSES)[number] | undefined;
  const cursor = one(search.cursor);
  const [{ data, response }, scopes] = await Promise.all([
    apiClient().GET("/api/v1/warehouses", {
      params: { query: { q, status: status ? [status] : undefined, cursor, limit: 25 } },
    }),
    permissionScopes(),
  ]);
  if (!data) {
    return (
      <p role="alert" className="text-sm text-red-700">
        {response.status === 403
          ? "You do not have access to warehouses."
          : "Warehouses could not be loaded. Try again shortly."}
      </p>
    );
  }
  const next = new URLSearchParams();
  for (const [k, v] of Object.entries({ q, status })) if (v) next.set(k, v);
  const firstPage = `/warehouses?${next}`;
  if (data.page.next_cursor) next.set("cursor", data.page.next_cursor);

  return (
    <>
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold tracking-tight">Warehouses</h1>
        {canCreateWarehouses(scopes) ? (
          <Link href="/warehouses/new" className={buttonVariants()}>
            New warehouse
          </Link>
        ) : null}
      </div>
      <form role="search" className="grid gap-3 sm:grid-cols-4" action="/warehouses">
        <Input
          name="q"
          aria-label="Search by code or name"
          placeholder="Search code or name"
          defaultValue={q}
          className="sm:col-span-2"
        />
        <Select name="status" aria-label="Status" defaultValue={status ?? ""}>
          <option value="">Active and inactive</option>
          {WAREHOUSE_STATUSES.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </Select>
        <button className={buttonVariants({ variant: "outline" })}>Search</button>
      </form>
      {data.data.length === 0 ? (
        <p className="text-sm text-zinc-500">No warehouses match.</p>
      ) : (
        <Table>
          <THead>
            <tr>
              <TH>Code</TH>
              <TH>Name</TH>
              <TH>Site</TH>
              <TH>Timezone</TH>
              <TH>Status</TH>
            </tr>
          </THead>
          <tbody>
            {data.data.map((w) => (
              <TRow key={w.id}>
                <TD className="font-mono">
                  <Link href={`/warehouses/${w.id}`} className="underline-offset-4 hover:underline">
                    {w.code}
                  </Link>
                </TD>
                <TD>{w.name}</TD>
                <TD>
                  {w.site.name} <span className="font-mono text-zinc-500">({w.site.code})</span>
                </TD>
                <TD>{w.timezone}</TD>
                <TD>
                  <StatusBadge status={w.status} />
                </TD>
              </TRow>
            ))}
          </tbody>
        </Table>
      )}
      <nav aria-label="Pages" className="flex gap-3 text-sm">
        {cursor ? (
          <Link href={firstPage} className={buttonVariants({ variant: "outline", size: "sm" })}>
            First page
          </Link>
        ) : null}
        {data.page.next_cursor ? (
          <Link
            href={`/warehouses?${next}`}
            className={buttonVariants({ variant: "outline", size: "sm" })}
          >
            Next page
          </Link>
        ) : null}
      </nav>
    </>
  );
}

export default function WarehousesPage({ searchParams }: PageProps<"/warehouses">) {
  return (
    <Suspense fallback={<p className="text-sm text-zinc-500">Loading warehouses…</p>}>
      <WarehouseList searchParams={searchParams} />
    </Suspense>
  );
}
