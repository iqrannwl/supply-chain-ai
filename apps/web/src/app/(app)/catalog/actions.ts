"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { apiClient } from "@/lib/api";
import { type FormState, problemState } from "@/lib/catalog";

/**
 * Server actions for the catalog screens. They run on the server with the user's session token;
 * the API decides every rule and permission, these only shape requests and errors.
 */

function text(form: FormData, name: string): string {
  const value = form.get(name);
  return typeof value === "string" ? value.trim() : "";
}

function optional(form: FormData, name: string): string | null {
  return text(form, name) || null;
}

function json<T>(form: FormData, name: string, fallback: T): T {
  try {
    return JSON.parse(text(form, name) || "null") ?? fallback;
  } catch {
    return fallback;
  }
}

function ifMatch(form: FormData) {
  return { "If-Match": `"v${text(form, "version")}"` };
}

// ---- products ----------------------------------------------------------------------------------

export async function createProduct(_: FormState, form: FormData): Promise<FormState> {
  const cost = optional(form, "standard_cost");
  const { data, error, response } = await apiClient().POST("/api/v1/products", {
    params: { header: { "Idempotency-Key": text(form, "idempotency_key") || null } },
    body: {
      sku: text(form, "sku"),
      name: text(form, "name"),
      description: optional(form, "description"),
      category_id: text(form, "category_id"),
      base_uom_id: text(form, "base_uom_id"),
      attributes: json(form, "attributes", {}),
      standard_cost: cost,
      standard_cost_currency: cost ? optional(form, "standard_cost_currency") : null,
      external_ref: optional(form, "external_ref"),
      status: text(form, "status") === "inactive" ? "inactive" : "active",
    },
  });
  if (!data) return problemState(error, response.status);
  redirect(`/catalog/products/${data.id}`);
}

export async function updateProduct(_: FormState, form: FormData): Promise<FormState> {
  const id = text(form, "id");
  const cost = optional(form, "standard_cost");
  const { data, error, response } = await apiClient().PATCH("/api/v1/products/{product_id}", {
    params: { path: { product_id: id }, header: ifMatch(form) },
    body: {
      name: text(form, "name"),
      description: optional(form, "description"),
      category_id: text(form, "category_id"),
      base_uom_id: text(form, "base_uom_id"),
      attributes: json(form, "attributes", {}),
      standard_cost: cost,
      standard_cost_currency: cost ? optional(form, "standard_cost_currency") : null,
      external_ref: optional(form, "external_ref"),
    },
  });
  if (!data) return problemState(error, response.status);
  redirect(`/catalog/products/${id}`);
}

const STATUS_PATHS = {
  activate: "/api/v1/products/{product_id}:activate",
  deactivate: "/api/v1/products/{product_id}:deactivate",
  archive: "/api/v1/products/{product_id}:archive",
} as const;

export async function changeProductStatus(_: FormState, form: FormData): Promise<FormState> {
  const id = text(form, "id");
  const action = text(form, "action") as keyof typeof STATUS_PATHS;
  if (!(action in STATUS_PATHS)) return { message: "Unknown action." };
  const { data, error, response } = await apiClient().POST(STATUS_PATHS[action], {
    params: { path: { product_id: id }, header: ifMatch(form) },
  });
  if (!data) return problemState(error, response.status);
  revalidatePath(`/catalog/products/${id}`);
  return { ok: true };
}

export async function addProductUnit(_: FormState, form: FormData): Promise<FormState> {
  const id = text(form, "id");
  const { data, error, response } = await apiClient().POST("/api/v1/products/{product_id}/uoms", {
    params: { path: { product_id: id }, header: ifMatch(form) },
    body: { uom_id: text(form, "uom_id"), factor_to_base: text(form, "factor_to_base") },
  });
  if (!data) return problemState(error, response.status);
  revalidatePath(`/catalog/products/${id}`);
  return { ok: true, message: "Unit added." };
}

export async function removeProductUnit(_: FormState, form: FormData): Promise<FormState> {
  const id = text(form, "id");
  const { data, error, response } = await apiClient().DELETE(
    "/api/v1/products/{product_id}/uoms/{uom_id}",
    { params: { path: { product_id: id, uom_id: text(form, "uom_id") }, header: ifMatch(form) } },
  );
  if (!data) return problemState(error, response.status);
  revalidatePath(`/catalog/products/${id}`);
  return { ok: true };
}

export async function addBarcode(_: FormState, form: FormData): Promise<FormState> {
  const id = text(form, "id");
  const type = text(form, "barcode_type") as "ean13" | "upc" | "gtin14" | "code128" | "internal";
  const { data, error, response } = await apiClient().POST(
    "/api/v1/products/{product_id}/barcodes",
    {
      params: { path: { product_id: id } },
      body: { barcode: text(form, "barcode"), barcode_type: type },
    },
  );
  if (!data) return problemState(error, response.status);
  revalidatePath(`/catalog/products/${id}`);
  return { ok: true, message: "Barcode added." };
}

export async function removeBarcode(_: FormState, form: FormData): Promise<FormState> {
  const id = text(form, "id");
  const { data, error, response } = await apiClient().DELETE(
    "/api/v1/products/{product_id}/barcodes/{barcode_id}",
    { params: { path: { product_id: id, barcode_id: text(form, "barcode_id") } } },
  );
  if (!data) return problemState(error, response.status);
  revalidatePath(`/catalog/products/${id}`);
  return { ok: true };
}

// ---- categories and units ----------------------------------------------------------------------

export async function createCategory(_: FormState, form: FormData): Promise<FormState> {
  const { data, error, response } = await apiClient().POST("/api/v1/categories", {
    body: {
      code: text(form, "code"),
      name: text(form, "name"),
      parent_id: optional(form, "parent_id"),
      attribute_schema: json(form, "attribute_schema", []),
    },
  });
  if (!data) return problemState(error, response.status);
  revalidatePath("/catalog/categories");
  return { ok: true, message: `Category ${data.code} created.` };
}

export async function archiveCategory(_: FormState, form: FormData): Promise<FormState> {
  const { data, error, response } = await apiClient().POST(
    "/api/v1/categories/{category_id}:archive",
    { params: { path: { category_id: text(form, "id") }, header: ifMatch(form) } },
  );
  if (!data) return problemState(error, response.status);
  revalidatePath("/catalog/categories");
  return { ok: true };
}

export async function createUom(_: FormState, form: FormData): Promise<FormState> {
  const { data, error, response } = await apiClient().POST("/api/v1/uoms", {
    body: {
      code: text(form, "code"),
      name: text(form, "name"),
      decimal_places: Number(text(form, "decimal_places") || "0"),
    },
  });
  if (!data) return problemState(error, response.status);
  revalidatePath("/catalog/uoms");
  return { ok: true, message: `Unit ${data.code} created.` };
}
