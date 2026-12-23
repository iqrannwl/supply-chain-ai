import { Badge, buttonVariants, Card, CardTitle, Table, TD, TH, THead, TRow } from "@scai/ui";
import Link from "next/link";
import { notFound } from "next/navigation";
import { connection } from "next/server";
import { Suspense } from "react";

import { ActionButton, ActionForm, SubmitButton } from "@/components/action-form";
import { SelectField, TextField } from "@/components/fields";
import { StatusBadge } from "@/components/status-badge";
import { apiClient } from "@/lib/api";
import { allPermissions, loadUoms, requireSession, tenantWidePermissions } from "@/lib/catalog";

import {
  addBarcode,
  addProductUnit,
  changeProductStatus,
  removeBarcode,
  removeProductUnit,
} from "../../actions";

const BARCODE_TYPES = [
  { value: "ean13", label: "EAN-13" },
  { value: "upc", label: "UPC-A" },
  { value: "gtin14", label: "GTIN-14" },
  { value: "code128", label: "Code 128" },
  { value: "internal", label: "Internal" },
];

async function ProductDetail({ params }: { params: Promise<{ id: string }> }) {
  await connection();
  const { id } = await params;
  await requireSession(`/catalog/products/${id}`);
  const [{ data: p, response }, uoms, permissions, readable] = await Promise.all([
    apiClient().GET("/api/v1/products/{product_id}", { params: { path: { product_id: id } } }),
    loadUoms(),
    tenantWidePermissions(),
    allPermissions(),
  ]);
  if (!p) {
    if (response.status === 404) notFound();
    return (
      <p role="alert" className="text-sm text-red-700">
        The product could not be loaded.
      </p>
    );
  }
  const [{ data: category }, suppliers] = await Promise.all([
    apiClient().GET("/api/v1/categories/{category_id}", {
      params: { path: { category_id: p.category.id } },
    }),
    readable.has("supplier:read")
      ? apiClient().GET("/api/v1/products/{product_id}/suppliers", {
          params: { path: { product_id: id } },
        })
      : Promise.resolve(null),
  ]);
  const labels = new Map(
    (category?.effective_attribute_schema ?? []).map((a) => [a.key, a.label] as const),
  );
  const canEdit = permissions.has("product:update") && p.status !== "archived";
  const used = new Set(p.uoms.map((u) => u.uom.id));
  const addable = uoms.filter((u) => !used.has(u.id));
  const base = { id: p.id, version: p.version };

  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <Link href="/catalog/products" className="text-sm text-zinc-500 hover:underline">
            ← Products
          </Link>
          <h1 className="mt-1 flex items-center gap-3 text-2xl font-semibold tracking-tight">
            <span className="font-mono">{p.sku}</span>
            <StatusBadge status={p.status} />
          </h1>
          <p className="text-zinc-600 dark:text-zinc-400">{p.name}</p>
        </div>
        {canEdit ? (
          <div className="flex flex-wrap items-start gap-2">
            <Link
              href={`/catalog/products/${p.id}/edit`}
              className={buttonVariants({ variant: "outline" })}
            >
              Edit
            </Link>
            {p.status === "active" ? (
              <ActionButton
                action={changeProductStatus}
                fields={{ ...base, action: "deactivate" }}
                variant="outline"
              >
                Deactivate
              </ActionButton>
            ) : (
              <ActionButton
                action={changeProductStatus}
                fields={{ ...base, action: "activate" }}
                variant="outline"
              >
                Activate
              </ActionButton>
            )}
            <ActionButton
              action={changeProductStatus}
              fields={{ ...base, action: "archive" }}
              variant="destructive"
              confirm={`Archive ${p.sku}? Archived products cannot be changed or used again.`}
            >
              Archive
            </ActionButton>
          </div>
        ) : null}
      </div>

      <Card>
        <CardTitle>Details</CardTitle>
        <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-3">
          <div>
            <dt className="text-zinc-500">Category</dt>
            <dd>{p.category.name}</dd>
          </div>
          <div>
            <dt className="text-zinc-500">Base unit</dt>
            <dd>
              {p.base_uom.name} ({p.base_uom.code})
            </dd>
          </div>
          <div>
            <dt className="text-zinc-500">Standard cost</dt>
            <dd>{p.standard_cost ? `${p.standard_cost} ${p.standard_cost_currency}` : "—"}</dd>
          </div>
          <div className="sm:col-span-3">
            <dt className="text-zinc-500">Description</dt>
            <dd>{p.description || "—"}</dd>
          </div>
          {Object.entries(p.attributes).map(([key, value]) => (
            <div key={key}>
              <dt className="text-zinc-500">{labels.get(key) ?? key}</dt>
              <dd>{typeof value === "boolean" ? (value ? "Yes" : "No") : String(value)}</dd>
            </div>
          ))}
        </dl>
      </Card>

      <Card>
        <CardTitle>Units of measure</CardTitle>
        <Table>
          <THead>
            <tr>
              <TH>Unit</TH>
              <TH>Base units per unit</TH>
              <TH>Use</TH>
              <TH />
            </tr>
          </THead>
          <tbody>
            {p.uoms.map((u) => (
              <TRow key={u.id}>
                <TD>
                  {u.uom.name} ({u.uom.code}) {u.is_base ? <Badge>base</Badge> : null}{" "}
                  {u.locked ? <Badge variant="muted">in use — locked</Badge> : null}
                </TD>
                <TD className="font-mono">{u.factor_to_base}</TD>
                <TD>{u.purpose.join(", ")}</TD>
                <TD className="text-right">
                  {canEdit && !u.is_base && !u.locked ? (
                    <ActionButton
                      action={removeProductUnit}
                      fields={{ ...base, uom_id: u.uom.id }}
                      variant="ghost"
                      size="sm"
                    >
                      Remove
                    </ActionButton>
                  ) : null}
                </TD>
              </TRow>
            ))}
          </tbody>
        </Table>
        {canEdit && addable.length ? (
          <ActionForm action={addProductUnit} fields={base} className="mt-4 max-w-xl">
            <div className="grid items-end gap-3 sm:grid-cols-3">
              <SelectField
                label="Add unit"
                name="uom_id"
                placeholder="Choose"
                options={addable.map((u) => ({ value: u.id, label: `${u.name} (${u.code})` }))}
              />
              <TextField
                label={`${p.base_uom.code} per unit`}
                name="factor_to_base"
                inputMode="decimal"
                placeholder="12"
              />
              <SubmitButton variant="outline">Add unit</SubmitButton>
            </div>
          </ActionForm>
        ) : null}
      </Card>

      <Card>
        <CardTitle>Barcodes</CardTitle>
        {p.barcodes.length === 0 ? <p className="text-sm text-zinc-500">No barcodes.</p> : null}
        <ul className="flex flex-col gap-2 text-sm">
          {p.barcodes.map((b) => (
            <li key={b.id} className="flex items-center gap-3">
              <span className="font-mono">{b.barcode}</span>
              <Badge variant="muted">{b.barcode_type}</Badge>
              {canEdit ? (
                <ActionButton
                  action={removeBarcode}
                  fields={{ id: p.id, barcode_id: b.id }}
                  variant="ghost"
                  size="sm"
                >
                  Remove
                </ActionButton>
              ) : null}
            </li>
          ))}
        </ul>
        {canEdit ? (
          <ActionForm action={addBarcode} fields={{ id: p.id }} className="mt-4 max-w-xl">
            <div className="grid items-end gap-3 sm:grid-cols-3">
              <TextField label="Barcode" name="barcode" />
              <SelectField label="Type" name="barcode_type" options={BARCODE_TYPES} />
              <SubmitButton variant="outline">Add barcode</SubmitButton>
            </div>
          </ActionForm>
        ) : null}
      </Card>

      {suppliers?.data ? (
        <Card>
          <CardTitle>Suppliers</CardTitle>
          {suppliers.data.length === 0 ? (
            <p className="text-sm text-zinc-500">No supplier sells this product yet.</p>
          ) : (
            <Table>
              <THead>
                <tr>
                  <TH>Supplier</TH>
                  <TH>Supplier SKU</TH>
                  <TH>Purchase unit</TH>
                  <TH>Pack</TH>
                  <TH>MOQ</TH>
                  <TH>Lead time</TH>
                </tr>
              </THead>
              <tbody>
                {suppliers.data.map((x) => (
                  <TRow key={x.id}>
                    <TD>
                      <Link
                        href={`/suppliers/${x.supplier.id}`}
                        className="underline-offset-4 hover:underline"
                      >
                        {x.supplier.name}
                      </Link>{" "}
                      {x.is_preferred ? <Badge>preferred</Badge> : null}{" "}
                      {x.status === "inactive" ? <Badge variant="muted">inactive</Badge> : null}
                    </TD>
                    <TD className="font-mono">{x.supplier_sku}</TD>
                    <TD>{x.purchase_uom.code}</TD>
                    <TD className="font-mono">{x.pack_size}</TD>
                    <TD className="font-mono">{x.moq ?? "—"}</TD>
                    <TD>{x.lead_time_days != null ? `${x.lead_time_days} days` : "—"}</TD>
                  </TRow>
                ))}
              </tbody>
            </Table>
          )}
        </Card>
      ) : null}
    </>
  );
}

export default function ProductPage({ params }: PageProps<"/catalog/products/[id]">) {
  return (
    <Suspense fallback={<p className="text-sm text-zinc-500">Loading product…</p>}>
      <ProductDetail params={params} />
    </Suspense>
  );
}
