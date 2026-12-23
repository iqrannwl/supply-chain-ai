import { buttonVariants, Input, Select, Table, TD, TH, THead, TRow } from "@scai/ui";
import Link from "next/link";
import { connection } from "next/server";
import { Suspense } from "react";

import { StatusBadge } from "@/components/status-badge";
import { apiClient } from "@/lib/api";
import {
  allPermissions,
  categoryOptions,
  loadCategories,
  requireSession,
  tenantWidePermissions,
} from "@/lib/catalog";
import { loadSupplierOptions } from "@/lib/suppliers";

type Search = Record<string, string | string[] | undefined>;
const SORTS = { sku: "SKU", name: "Name", "-updated_at": "Recently changed" } as const;
const STATUSES = ["active", "inactive", "archived"] as const;

function one(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value || undefined;
}

async function ProductList({ searchParams }: { searchParams: Promise<Search> }) {
  await connection();
  const search = await searchParams;
  await requireSession("/catalog/products");
  const q = one(search.q);
  const categoryId = one(search.category_id);
  const supplierId = one(search.supplier_id);
  const status = one(search.status) as (typeof STATUSES)[number] | undefined;
  const sort = (one(search.sort) ?? "sku") as keyof typeof SORTS;
  const cursor = one(search.cursor);

  const readable = await allPermissions();
  const [{ data, response }, categories, permissions, suppliers] = await Promise.all([
    apiClient().GET("/api/v1/products", {
      params: {
        query: {
          q,
          category_id: categoryId,
          supplier_id: supplierId,
          status: status ? [status] : undefined,
          sort: sort in SORTS ? sort : "sku",
          cursor,
          limit: 25,
        },
      },
    }),
    loadCategories(),
    tenantWidePermissions(),
    readable.has("supplier:read") ? loadSupplierOptions() : Promise.resolve([]),
  ]);
  if (!data) {
    return (
      <p role="alert" className="text-sm text-red-700">
        {response.status === 403
          ? "You do not have access to the catalog."
          : "Products could not be loaded. Try again shortly."}
      </p>
    );
  }
  const next = new URLSearchParams();
  for (const [k, v] of Object.entries({
    q,
    category_id: categoryId,
    supplier_id: supplierId,
    status,
    sort,
  })) {
    if (v) next.set(k, v);
  }
  const firstPage = `/catalog/products?${next}`;
  if (data.page.next_cursor) next.set("cursor", data.page.next_cursor);

  return (
    <>
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold tracking-tight">Products</h1>
        {permissions.has("product:create") ? (
          <Link href="/catalog/products/new" className={buttonVariants()}>
            New product
          </Link>
        ) : null}
      </div>
      <form role="search" className="grid gap-3 sm:grid-cols-6" action="/catalog/products">
        <Input
          name="q"
          aria-label="Search by SKU or name"
          placeholder="Search SKU or name"
          defaultValue={q}
          className="sm:col-span-2"
        />
        <Select name="category_id" aria-label="Category" defaultValue={categoryId ?? ""}>
          <option value="">All categories</option>
          {categoryOptions(categories).map((c) => (
            <option key={c.id} value={c.id}>
              {c.label}
            </option>
          ))}
        </Select>
        {suppliers.length ? (
          <Select name="supplier_id" aria-label="Supplier" defaultValue={supplierId ?? ""}>
            <option value="">All suppliers</option>
            {suppliers.map((s) => (
              <option key={s.id} value={s.id}>
                {s.code} — {s.legal_name}
              </option>
            ))}
          </Select>
        ) : null}
        <Select name="status" aria-label="Status" defaultValue={status ?? ""}>
          <option value="">Active and inactive</option>
          {STATUSES.map((s) => (
            <option key={s} value={s}>
              {s}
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
        <p className="text-sm text-zinc-500">No products match.</p>
      ) : (
        <Table>
          <THead>
            <tr>
              <TH>SKU</TH>
              <TH>Name</TH>
              <TH>Category</TH>
              <TH>Base unit</TH>
              <TH>Status</TH>
            </tr>
          </THead>
          <tbody>
            {data.data.map((p) => (
              <TRow key={p.id}>
                <TD className="font-mono">
                  <Link
                    href={`/catalog/products/${p.id}`}
                    className="underline-offset-4 hover:underline"
                  >
                    {p.sku}
                  </Link>
                </TD>
                <TD>{p.name}</TD>
                <TD>{p.category.name}</TD>
                <TD>{p.base_uom.code}</TD>
                <TD>
                  <StatusBadge status={p.status} />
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
            href={`/catalog/products?${next}`}
            className={buttonVariants({ variant: "outline", size: "sm" })}
          >
            Next page
          </Link>
        ) : null}
      </nav>
    </>
  );
}

export default function ProductsPage({ searchParams }: PageProps<"/catalog/products">) {
  return (
    <Suspense fallback={<p className="text-sm text-zinc-500">Loading products…</p>}>
      <ProductList searchParams={searchParams} />
    </Suspense>
  );
}
