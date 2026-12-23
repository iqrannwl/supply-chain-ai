import {
  Alert,
  Badge,
  buttonVariants,
  Card,
  CardTitle,
  Table,
  TD,
  TH,
  THead,
  TRow,
} from "@scai/ui";
import Link from "next/link";
import { notFound } from "next/navigation";
import { connection } from "next/server";
import { Suspense } from "react";

import { ActionButton, ActionForm, SubmitButton } from "@/components/action-form";
import { SelectField, TextField } from "@/components/fields";
import { StatusBadge } from "@/components/status-badge";
import { apiClient } from "@/lib/api";
import {
  categoryOptions,
  loadCategories,
  loadUoms,
  requireSession,
  tenantWidePermissions,
} from "@/lib/catalog";
import { loadIdentifierFields } from "@/lib/suppliers";

import {
  addAddress,
  addContact,
  addCrossRef,
  addSupplierCategory,
  changeSupplierStatus,
  removeAddress,
  removeContact,
  removeSupplierCategory,
  updateCrossRef,
} from "../actions";

const ADDRESS_TYPES = [
  { value: "order", label: "Order" },
  { value: "remit", label: "Remit to" },
  { value: "ship_from", label: "Ship from" },
];
const EDITABLE = new Set(["draft", "rejected", "approved", "suspended"]);

function Detail({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-zinc-500">{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

/** A status change that needs a reason (reject, suspend). */
function ReasonAction({
  fields,
  label,
  variant = "outline",
}: {
  fields: Record<string, string | number>;
  label: string;
  variant?: "outline" | "destructive";
}) {
  return (
    <ActionForm action={changeSupplierStatus} fields={fields} className="w-64">
      <TextField label={`Reason to ${label.toLowerCase()}`} name="reason" required />
      <div>
        <SubmitButton variant={variant} size="sm">
          {label}
        </SubmitButton>
      </div>
    </ActionForm>
  );
}

async function SupplierDetail({ params }: { params: Promise<{ id: string }> }) {
  await connection();
  const { id } = await params;
  await requireSession(`/suppliers/${id}`);
  const api = apiClient();
  const [{ data: s, response }, permissions, { fields: idFields }] = await Promise.all([
    api.GET("/api/v1/suppliers/{supplier_id}", { params: { path: { supplier_id: id } } }),
    tenantWidePermissions(),
    loadIdentifierFields(),
  ]);
  if (!s) {
    if (response.status === 404) notFound();
    return (
      <p role="alert" className="text-sm text-red-700">
        The supplier could not be loaded.
      </p>
    );
  }
  const canUpdate = permissions.has("supplier:update");
  const canApprove = permissions.has("supplier:approve");
  const canManage = permissions.has("supplier:manage_status");
  const editable = EDITABLE.has(s.status);
  const [crossrefs, scorecard, categories, products, uoms] = await Promise.all([
    api.GET("/api/v1/suppliers/{supplier_id}/products", { params: { path: { supplier_id: id } } }),
    api.GET("/api/v1/suppliers/{supplier_id}/scorecard", {
      params: { path: { supplier_id: id } },
    }),
    canUpdate && editable ? loadCategories() : Promise.resolve([]),
    canUpdate && s.status !== "archived"
      ? api.GET("/api/v1/products", { params: { query: { limit: 200, status: ["active"] } } })
      : Promise.resolve(null),
    canUpdate && s.status !== "archived" ? loadUoms() : Promise.resolve([]),
  ]);
  const base = { id: s.id, version: s.version };
  const labels = new Map(idFields.map((f) => [f.key, f.label] as const));
  const linked = new Set(s.categories.map((c) => c.id));

  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <Link href="/suppliers" className="text-sm text-zinc-500 hover:underline">
            ← Suppliers
          </Link>
          <h1 className="mt-1 flex items-center gap-3 text-2xl font-semibold tracking-tight">
            <span className="font-mono">{s.code}</span>
            <StatusBadge status={s.status} />
          </h1>
          <p className="text-zinc-600 dark:text-zinc-400">{s.legal_name}</p>
        </div>
        <div className="flex flex-wrap items-start gap-2">
          {canUpdate && editable ? (
            <Link
              href={`/suppliers/${s.id}/edit`}
              className={buttonVariants({ variant: "outline" })}
            >
              Edit
            </Link>
          ) : null}
          {canUpdate && s.status === "draft" ? (
            <ActionButton action={changeSupplierStatus} fields={{ ...base, action: "submit" }}>
              Submit for approval
            </ActionButton>
          ) : null}
          {canApprove && s.status === "pending_approval" ? (
            <>
              <ActionButton action={changeSupplierStatus} fields={{ ...base, action: "approve" }}>
                Approve
              </ActionButton>
              <ReasonAction fields={{ ...base, action: "reject" }} label="Reject" />
            </>
          ) : null}
          {canUpdate && s.status === "rejected" ? (
            <ActionButton
              action={changeSupplierStatus}
              fields={{ ...base, action: "revise" }}
              variant="outline"
            >
              Revise
            </ActionButton>
          ) : null}
          {canManage && s.status === "approved" ? (
            <ReasonAction fields={{ ...base, action: "suspend" }} label="Suspend" />
          ) : null}
          {canApprove && s.status === "suspended" ? (
            <ActionButton action={changeSupplierStatus} fields={{ ...base, action: "reinstate" }}>
              Reinstate
            </ActionButton>
          ) : null}
          {canManage && editable ? (
            <ActionButton
              action={changeSupplierStatus}
              fields={{ ...base, action: "archive" }}
              variant="destructive"
              confirm={`Archive ${s.code}? Archived suppliers cannot be used or changed again.`}
            >
              Archive
            </ActionButton>
          ) : null}
        </div>
      </div>

      {s.status_reason ? (
        <Alert variant={s.status === "approved" ? "default" : "warning"}>
          <strong>{s.status === "rejected" ? "Rejected" : "Reason"}:</strong> {s.status_reason}
        </Alert>
      ) : null}
      {s.status === "pending_approval" ? (
        <Alert>Waiting for approval. The supplier cannot change until it is decided.</Alert>
      ) : null}

      <Card>
        <CardTitle>Details</CardTitle>
        <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-3">
          <Detail label="Trading name">{s.trading_name || "—"}</Detail>
          <Detail label="Country">{s.country ?? "—"}</Detail>
          <Detail label="Default currency">{s.default_currency}</Detail>
          <Detail label="Payment terms">
            {[
              s.payment_terms_text,
              s.payment_terms_net_days != null ? `${s.payment_terms_net_days} days` : null,
            ]
              .filter(Boolean)
              .join(" · ") || "—"}
          </Detail>
          <Detail label="Incoterms">{s.incoterms || "—"}</Detail>
          {Object.entries(s.identifiers).map(([key, value]) => (
            <Detail key={key} label={labels.get(key) ?? key}>
              <span className="font-mono">{value}</span>
            </Detail>
          ))}
          <div className="sm:col-span-3">
            <Detail label="Notes (internal)">{s.notes || "—"}</Detail>
          </div>
          {s.duplicate_override_reason ? (
            <div className="sm:col-span-3">
              <Detail label="Created despite possible duplicates">
                {s.duplicate_override_reason}
              </Detail>
            </div>
          ) : null}
        </dl>
      </Card>

      <Card>
        <CardTitle>Contacts</CardTitle>
        {s.contacts.length === 0 ? <p className="text-sm text-zinc-500">No contacts.</p> : null}
        <ul className="flex flex-col gap-2 text-sm">
          {s.contacts.map((c) => (
            <li key={c.id} className="flex flex-wrap items-center gap-3">
              <span className="font-medium">{c.name}</span>
              {c.is_primary ? <Badge>primary</Badge> : null}
              {c.status === "inactive" ? <Badge variant="muted">inactive</Badge> : null}
              <span className="text-zinc-500">
                {[c.role_title, c.email, c.phone].filter(Boolean).join(" · ")}
              </span>
              {canUpdate && editable ? (
                <ActionButton
                  action={removeContact}
                  fields={{ ...base, contact_id: c.id }}
                  variant="ghost"
                  size="sm"
                >
                  Remove
                </ActionButton>
              ) : null}
            </li>
          ))}
        </ul>
        {canUpdate && editable ? (
          <ActionForm action={addContact} fields={base} className="mt-4">
            <div className="grid items-end gap-3 sm:grid-cols-5">
              <TextField label="Name" name="name" />
              <TextField label="Email" name="email" type="email" />
              <TextField label="Phone" name="phone" />
              <TextField label="Role" name="role_title" />
              <div className="flex items-center gap-3">
                <label className="flex items-center gap-1 text-sm">
                  <input type="checkbox" name="is_primary" /> Primary
                </label>
                <SubmitButton variant="outline">Add contact</SubmitButton>
              </div>
            </div>
          </ActionForm>
        ) : null}
      </Card>

      <Card>
        <CardTitle>Addresses</CardTitle>
        {s.addresses.length === 0 ? <p className="text-sm text-zinc-500">No addresses.</p> : null}
        <ul className="flex flex-col gap-2 text-sm">
          {s.addresses.map((a) => (
            <li key={a.id} className="flex flex-wrap items-center gap-3">
              <Badge variant="muted">{a.type.replace("_", " ")}</Badge>
              {a.is_default ? <Badge>default</Badge> : null}
              <span>
                {[a.line1, a.line2, a.city, a.region, a.postal_code, a.country]
                  .filter(Boolean)
                  .join(", ")}
              </span>
              {canUpdate && editable ? (
                <ActionButton
                  action={removeAddress}
                  fields={{ ...base, address_id: a.id }}
                  variant="ghost"
                  size="sm"
                >
                  Remove
                </ActionButton>
              ) : null}
            </li>
          ))}
        </ul>
        {canUpdate && editable ? (
          <ActionForm action={addAddress} fields={base} className="mt-4">
            <div className="grid items-end gap-3 sm:grid-cols-4">
              <SelectField label="Type" name="type" options={ADDRESS_TYPES} />
              <TextField label="Street" name="line1" />
              <TextField label="Line 2" name="line2" />
              <TextField label="City" name="city" />
              <TextField label="Region" name="region" />
              <TextField label="Postal code" name="postal_code" />
              <TextField label="Country (ISO)" name="country" maxLength={2} placeholder="US" />
              <div className="flex items-center gap-3">
                <label className="flex items-center gap-1 text-sm">
                  <input type="checkbox" name="is_default" /> Default
                </label>
                <SubmitButton variant="outline">Add address</SubmitButton>
              </div>
            </div>
          </ActionForm>
        ) : null}
      </Card>

      <Card>
        <CardTitle>Approved categories</CardTitle>
        {s.categories.length === 0 ? (
          <p className="text-sm text-zinc-500">Not approved for any category yet.</p>
        ) : null}
        <ul className="flex flex-wrap gap-2 text-sm">
          {s.categories.map((c) => (
            <li key={c.id} className="flex items-center gap-1">
              <Badge variant="muted">
                {c.name} ({c.code})
              </Badge>
              {canUpdate && editable ? (
                <ActionButton
                  action={removeSupplierCategory}
                  fields={{ ...base, category_id: c.id }}
                  variant="ghost"
                  size="sm"
                >
                  Remove
                </ActionButton>
              ) : null}
            </li>
          ))}
        </ul>
        {canUpdate && editable ? (
          <ActionForm action={addSupplierCategory} fields={base} className="mt-4 max-w-xl">
            <div className="grid items-end gap-3 sm:grid-cols-3">
              <div className="sm:col-span-2">
                <SelectField
                  label="Approve for category"
                  name="category_id"
                  placeholder="Choose"
                  options={categoryOptions(categories)
                    .filter((c) => !linked.has(c.id))
                    .map((c) => ({ value: c.id, label: c.label }))}
                />
              </div>
              <SubmitButton variant="outline">Add category</SubmitButton>
            </div>
          </ActionForm>
        ) : null}
      </Card>

      <Card>
        <CardTitle>Products supplied</CardTitle>
        {(crossrefs.data ?? []).length === 0 ? (
          <p className="text-sm text-zinc-500">No product cross-references.</p>
        ) : (
          <Table>
            <THead>
              <tr>
                <TH>Supplier SKU</TH>
                <TH>Product</TH>
                <TH>Purchase unit</TH>
                <TH>Pack</TH>
                <TH>MOQ</TH>
                <TH>Lead time</TH>
                <TH>Last quoted</TH>
                <TH />
              </tr>
            </THead>
            <tbody>
              {(crossrefs.data ?? []).map((x) => (
                <TRow key={x.id}>
                  <TD className="font-mono">{x.supplier_sku}</TD>
                  <TD>
                    <Link
                      href={`/catalog/products/${x.product.id}`}
                      className="font-mono underline-offset-4 hover:underline"
                    >
                      {x.product.code}
                    </Link>{" "}
                    {x.is_preferred ? <Badge>preferred</Badge> : null}{" "}
                    {x.status === "inactive" ? <Badge variant="muted">inactive</Badge> : null}
                  </TD>
                  <TD>{x.purchase_uom.code}</TD>
                  <TD className="font-mono">{x.pack_size}</TD>
                  <TD className="font-mono">{x.moq ?? "—"}</TD>
                  <TD>{x.lead_time_days != null ? `${x.lead_time_days} days` : "—"}</TD>
                  <TD className="font-mono">
                    {x.last_quoted_unit_price
                      ? `${x.last_quoted_unit_price} ${x.last_quoted_currency}`
                      : "—"}
                  </TD>
                  <TD className="text-right">
                    {canUpdate && s.status !== "archived" ? (
                      <div className="flex justify-end gap-1">
                        {!x.is_preferred && x.status === "active" ? (
                          <ActionButton
                            action={updateCrossRef}
                            fields={{
                              id: s.id,
                              crossref_id: x.id,
                              version: x.version,
                              change: "prefer",
                            }}
                            variant="ghost"
                            size="sm"
                          >
                            Make preferred
                          </ActionButton>
                        ) : null}
                        <ActionButton
                          action={updateCrossRef}
                          fields={{
                            id: s.id,
                            crossref_id: x.id,
                            version: x.version,
                            change: x.status === "active" ? "deactivate" : "activate",
                          }}
                          variant="ghost"
                          size="sm"
                        >
                          {x.status === "active" ? "Deactivate" : "Activate"}
                        </ActionButton>
                      </div>
                    ) : null}
                  </TD>
                </TRow>
              ))}
            </tbody>
          </Table>
        )}
        {products?.data ? (
          <ActionForm action={addCrossRef} fields={{ id: s.id }} className="mt-4">
            <div className="grid items-end gap-3 sm:grid-cols-4">
              <SelectField
                label="Product"
                name="product_id"
                placeholder="Choose"
                options={products.data.data.map((p) => ({
                  value: p.id,
                  label: `${p.sku} — ${p.name}`,
                }))}
              />
              <TextField label="Supplier SKU" name="supplier_sku" />
              <SelectField
                label="Purchase unit"
                name="purchase_uom_id"
                placeholder="Choose"
                options={uoms.map((u) => ({ value: u.id, label: `${u.name} (${u.code})` }))}
              />
              <TextField label="Pack size" name="pack_size" inputMode="decimal" placeholder="1" />
              <TextField label="MOQ" name="moq" inputMode="decimal" />
              <TextField label="Lead time (days)" name="lead_time_days" inputMode="numeric" />
              <div className="flex items-center gap-3">
                <label className="flex items-center gap-1 text-sm">
                  <input type="checkbox" name="is_preferred" /> Preferred
                </label>
                <SubmitButton variant="outline">Add product</SubmitButton>
              </div>
            </div>
          </ActionForm>
        ) : null}
      </Card>

      <Card>
        <CardTitle>Scorecard</CardTitle>
        {(scorecard.data ?? []).length === 0 ? (
          <p className="text-sm text-zinc-500">
            No scorecard data yet. It is computed from receipts and quotations once purchasing is in
            use.
          </p>
        ) : (
          <Table>
            <THead>
              <tr>
                <TH>Period</TH>
                <TH>On time</TH>
                <TH>Quantity accuracy</TH>
                <TH>Quote response</TH>
                <TH>Lead time variance</TH>
              </tr>
            </THead>
            <tbody>
              {(scorecard.data ?? []).map((p) => (
                <TRow key={p.period_start}>
                  <TD>
                    {p.period_start} – {p.period_end}
                  </TD>
                  <TD>{p.on_time_delivery_pct ? `${p.on_time_delivery_pct}%` : "—"}</TD>
                  <TD>{p.quantity_accuracy_pct ? `${p.quantity_accuracy_pct}%` : "—"}</TD>
                  <TD>{p.quote_response_rate_pct ? `${p.quote_response_rate_pct}%` : "—"}</TD>
                  <TD>
                    {p.avg_lead_time_variance_days ? `${p.avg_lead_time_variance_days} days` : "—"}
                  </TD>
                </TRow>
              ))}
            </tbody>
          </Table>
        )}
      </Card>
    </>
  );
}

export default function SupplierPage({ params }: PageProps<"/suppliers/[id]">) {
  return (
    <Suspense fallback={<p className="text-sm text-zinc-500">Loading supplier…</p>}>
      <SupplierDetail params={params} />
    </Suspense>
  );
}
