import { buttonVariants, Input, Select, Table, TD, TH, THead, TRow } from "@scai/ui";
import Link from "next/link";
import { connection } from "next/server";
import { Suspense } from "react";

import { StatusBadge } from "@/components/status-badge";
import { apiClient } from "@/lib/api";
import { requireSession, tenantWidePermissions } from "@/lib/catalog";
import { SUPPLIER_STATUSES } from "@/lib/suppliers";

type Search = Record<string, string | string[] | undefined>;
const SORTS = { code: "Code", legal_name: "Name", "-updated_at": "Recently changed" } as const;

function one(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value || undefined;
}

async function SupplierList({ searchParams }: { searchParams: Promise<Search> }) {
  await connection();
  const search = await searchParams;
  await requireSession("/suppliers");
  const q = one(search.q);
  const status = one(search.status) as (typeof SUPPLIER_STATUSES)[number] | undefined;
  const sort = (one(search.sort) ?? "code") as keyof typeof SORTS;
  const cursor = one(search.cursor);

  const [{ data, response }, permissions] = await Promise.all([
    apiClient().GET("/api/v1/suppliers", {
      params: {
        query: {
          q,
          status: status ? [status] : undefined,
          sort: sort in SORTS ? sort : "code",
          cursor,
          limit: 25,
        },
      },
    }),
    tenantWidePermissions(),
  ]);
  if (!data) {
    return (
      <p role="alert" className="text-sm text-red-700">
        {response.status === 403
          ? "You do not have access to suppliers."
          : "Suppliers could not be loaded. Try again shortly."}
      </p>
    );
  }
  const next = new URLSearchParams();
  for (const [k, v] of Object.entries({ q, status, sort })) if (v) next.set(k, v);
  const firstPage = `/suppliers?${next}`;
  if (data.page.next_cursor) next.set("cursor", data.page.next_cursor);

  return (
    <>
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold tracking-tight">Suppliers</h1>
        <div className="flex gap-2">
          {permissions.has("tenant:configure") ? (
            <Link href="/suppliers/settings" className={buttonVariants({ variant: "outline" })}>
              Identifier fields
            </Link>
          ) : null}
          {permissions.has("supplier:create") ? (
            <Link href="/suppliers/new" className={buttonVariants()}>
              New supplier
            </Link>
          ) : null}
        </div>
      </div>
      <form role="search" className="grid gap-3 sm:grid-cols-4" action="/suppliers">
        <Input
          name="q"
          aria-label="Search by code or name"
          placeholder="Search code or name"
          defaultValue={q}
          className="sm:col-span-2"
        />
        <Select name="status" aria-label="Status" defaultValue={status ?? ""}>
          <option value="">All except archived</option>
          {SUPPLIER_STATUSES.map((s) => (
            <option key={s} value={s}>
              {s.replace("_", " ")}
            </option>
          ))}
        </Select>
        <div className="flex gap-2">
          <Select name="sort" aria-label="Sort" defaultValue={sort}>
            {Object.entries(SORTS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </Select>
          <button className={buttonVariants({ variant: "outline" })}>Search</button>
        </div>
      </form>
      {data.data.length === 0 ? (
        <p className="text-sm text-zinc-500">No suppliers match.</p>
      ) : (
        <Table>
          <THead>
            <tr>
              <TH>Code</TH>
              <TH>Legal name</TH>
              <TH>Country</TH>
              <TH>Currency</TH>
              <TH>Status</TH>
            </tr>
          </THead>
          <tbody>
            {data.data.map((s) => (
              <TRow key={s.id}>
                <TD className="font-mono">
                  <Link href={`/suppliers/${s.id}`} className="underline-offset-4 hover:underline">
                    {s.code}
                  </Link>
                </TD>
                <TD>{s.legal_name}</TD>
                <TD>{s.country ?? "—"}</TD>
                <TD>{s.default_currency}</TD>
                <TD>
                  <StatusBadge status={s.status} />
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
            href={`/suppliers?${next}`}
            className={buttonVariants({ variant: "outline", size: "sm" })}
          >
            Next page
          </Link>
        ) : null}
      </nav>
    </>
  );
}

export default function SuppliersPage({ searchParams }: PageProps<"/suppliers">) {
  return (
    <Suspense fallback={<p className="text-sm text-zinc-500">Loading suppliers…</p>}>
      <SupplierList searchParams={searchParams} />
    </Suspense>
  );
}
