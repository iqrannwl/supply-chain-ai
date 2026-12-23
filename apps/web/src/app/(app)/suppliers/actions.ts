"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { apiClient } from "@/lib/api";
import { type FormState, problemState } from "@/lib/catalog";

/**
 * Server actions for the supplier screens. They run on the server with the user's session token;
 * the API decides every rule and permission, these only shape requests and errors.
 */

function text(form: FormData, name: string): string {
  const value = form.get(name);
  return typeof value === "string" ? value.trim() : "";
}

function optional(form: FormData, name: string): string | null {
  return text(form, name) || null;
}

function optionalInt(form: FormData, name: string): number | null {
  const value = text(form, name);
  return value === "" ? null : Number(value);
}

function identifiers(form: FormData): Record<string, string | null> {
  try {
    return JSON.parse(text(form, "identifiers") || "{}") ?? {};
  } catch {
    return {};
  }
}

function ifMatch(form: FormData) {
  return { "If-Match": `"v${text(form, "version")}"` };
}

function supplierFields(form: FormData) {
  return {
    legal_name: text(form, "legal_name"),
    trading_name: optional(form, "trading_name"),
    country: optional(form, "country")?.toUpperCase() ?? null,
    default_currency: text(form, "default_currency").toUpperCase(),
    identifiers: identifiers(form),
    payment_terms_text: optional(form, "payment_terms_text"),
    payment_terms_net_days: optionalInt(form, "payment_terms_net_days"),
    incoterms: optional(form, "incoterms"),
    notes: optional(form, "notes"),
  };
}

function refresh(id: string) {
  revalidatePath(`/suppliers/${id}`);
}

// ---- suppliers ---------------------------------------------------------------------------------

export async function createSupplier(_: FormState, form: FormData): Promise<FormState> {
  const acknowledge = text(form, "acknowledge_duplicates") === "on";
  const { data, error, response } = await apiClient().POST("/api/v1/suppliers", {
    params: { header: { "Idempotency-Key": text(form, "idempotency_key") || null } },
    body: {
      code: text(form, "code"),
      ...supplierFields(form),
      acknowledge_duplicates: acknowledge,
      duplicate_reason: acknowledge ? optional(form, "duplicate_reason") : null,
    },
  });
  if (!data) {
    const state = problemState(error, response.status);
    if (state.code === "POSSIBLE_DUPLICATE") {
      state.message = "This supplier may already exist. Check the suppliers named below.";
    }
    return state;
  }
  redirect(`/suppliers/${data.id}`);
}

export async function updateSupplier(_: FormState, form: FormData): Promise<FormState> {
  const id = text(form, "id");
  const { data, error, response } = await apiClient().PATCH("/api/v1/suppliers/{supplier_id}", {
    params: { path: { supplier_id: id }, header: ifMatch(form) },
    body: supplierFields(form),
  });
  if (!data) return problemState(error, response.status);
  redirect(`/suppliers/${id}`);
}

const STATUS_PATHS = {
  submit: "/api/v1/suppliers/{supplier_id}:submit",
  approve: "/api/v1/suppliers/{supplier_id}:approve",
  reject: "/api/v1/suppliers/{supplier_id}:reject",
  revise: "/api/v1/suppliers/{supplier_id}:revise",
  suspend: "/api/v1/suppliers/{supplier_id}:suspend",
  reinstate: "/api/v1/suppliers/{supplier_id}:reinstate",
  archive: "/api/v1/suppliers/{supplier_id}:archive",
} as const;

export async function changeSupplierStatus(_: FormState, form: FormData): Promise<FormState> {
  const id = text(form, "id");
  const action = text(form, "action") as keyof typeof STATUS_PATHS;
  if (!(action in STATUS_PATHS)) return { message: "Unknown action." };
  const { data, error, response } = await apiClient().POST(STATUS_PATHS[action], {
    params: { path: { supplier_id: id }, header: ifMatch(form) },
    body: { reason: optional(form, "reason") },
  });
  if (!data) return problemState(error, response.status);
  refresh(id);
  return { ok: true };
}

// ---- contacts, addresses, categories -----------------------------------------------------------

export async function addContact(_: FormState, form: FormData): Promise<FormState> {
  const id = text(form, "id");
  const { data, error, response } = await apiClient().POST(
    "/api/v1/suppliers/{supplier_id}/contacts",
    {
      params: { path: { supplier_id: id }, header: ifMatch(form) },
      body: {
        name: text(form, "name"),
        email: optional(form, "email"),
        phone: optional(form, "phone"),
        role_title: optional(form, "role_title"),
        is_primary: text(form, "is_primary") === "on",
      },
    },
  );
  if (!data) return problemState(error, response.status);
  refresh(id);
  return { ok: true, message: "Contact added." };
}

export async function removeContact(_: FormState, form: FormData): Promise<FormState> {
  const id = text(form, "id");
  const { data, error, response } = await apiClient().DELETE(
    "/api/v1/suppliers/{supplier_id}/contacts/{contact_id}",
    {
      params: {
        path: { supplier_id: id, contact_id: text(form, "contact_id") },
        header: ifMatch(form),
      },
    },
  );
  if (!data) return problemState(error, response.status);
  refresh(id);
  return { ok: true };
}

export async function addAddress(_: FormState, form: FormData): Promise<FormState> {
  const id = text(form, "id");
  const type = text(form, "type") as "remit" | "order" | "ship_from";
  const { data, error, response } = await apiClient().POST(
    "/api/v1/suppliers/{supplier_id}/addresses",
    {
      params: { path: { supplier_id: id }, header: ifMatch(form) },
      body: {
        type,
        line1: text(form, "line1"),
        line2: optional(form, "line2"),
        city: text(form, "city"),
        region: optional(form, "region"),
        postal_code: optional(form, "postal_code"),
        country: text(form, "country").toUpperCase(),
        is_default: text(form, "is_default") === "on",
      },
    },
  );
  if (!data) return problemState(error, response.status);
  refresh(id);
  return { ok: true, message: "Address added." };
}

export async function removeAddress(_: FormState, form: FormData): Promise<FormState> {
  const id = text(form, "id");
  const { data, error, response } = await apiClient().DELETE(
    "/api/v1/suppliers/{supplier_id}/addresses/{address_id}",
    {
      params: {
        path: { supplier_id: id, address_id: text(form, "address_id") },
        header: ifMatch(form),
      },
    },
  );
  if (!data) return problemState(error, response.status);
  refresh(id);
  return { ok: true };
}

export async function addSupplierCategory(_: FormState, form: FormData): Promise<FormState> {
  const id = text(form, "id");
  const { data, error, response } = await apiClient().POST(
    "/api/v1/suppliers/{supplier_id}/categories",
    {
      params: { path: { supplier_id: id }, header: ifMatch(form) },
      body: { category_id: text(form, "category_id") },
    },
  );
  if (!data) return problemState(error, response.status);
  refresh(id);
  return { ok: true };
}

export async function removeSupplierCategory(_: FormState, form: FormData): Promise<FormState> {
  const id = text(form, "id");
  const { data, error, response } = await apiClient().DELETE(
    "/api/v1/suppliers/{supplier_id}/categories/{category_id}",
    {
      params: {
        path: { supplier_id: id, category_id: text(form, "category_id") },
        header: ifMatch(form),
      },
    },
  );
  if (!data) return problemState(error, response.status);
  refresh(id);
  return { ok: true };
}

// ---- product cross-references ------------------------------------------------------------------

export async function addCrossRef(_: FormState, form: FormData): Promise<FormState> {
  const id = text(form, "id");
  const { data, error, response } = await apiClient().POST(
    "/api/v1/suppliers/{supplier_id}/products",
    {
      params: { path: { supplier_id: id } },
      body: {
        product_id: text(form, "product_id"),
        supplier_sku: text(form, "supplier_sku"),
        purchase_uom_id: text(form, "purchase_uom_id"),
        pack_size: text(form, "pack_size") || "1",
        moq: optional(form, "moq"),
        lead_time_days: optionalInt(form, "lead_time_days"),
        is_preferred: text(form, "is_preferred") === "on",
      },
    },
  );
  if (!data) return problemState(error, response.status);
  refresh(id);
  return { ok: true, message: "Product added." };
}

export async function updateCrossRef(_: FormState, form: FormData): Promise<FormState> {
  const id = text(form, "id");
  const change = text(form, "change");
  const body =
    change === "prefer"
      ? { is_preferred: true }
      : { status: (change === "activate" ? "active" : "inactive") as "active" | "inactive" };
  const { data, error, response } = await apiClient().PATCH(
    "/api/v1/suppliers/{supplier_id}/products/{crossref_id}",
    {
      params: {
        path: { supplier_id: id, crossref_id: text(form, "crossref_id") },
        header: ifMatch(form),
      },
      body,
    },
  );
  if (!data) return problemState(error, response.status);
  refresh(id);
  return { ok: true };
}

// ---- identifier fields ---------------------------------------------------------------------------

export async function saveIdentifierFields(_: FormState, form: FormData): Promise<FormState> {
  let fields: unknown[] = [];
  try {
    fields = JSON.parse(text(form, "fields") || "[]");
  } catch {
    return { message: "The field list could not be read." };
  }
  const { data, error, response } = await apiClient().PUT("/api/v1/supplier-identifier-fields", {
    params: { header: ifMatch(form) },
    body: { fields: fields as never },
  });
  if (!data) return problemState(error, response.status);
  revalidatePath("/suppliers/settings");
  return { ok: true, message: "Identifier fields saved." };
}
