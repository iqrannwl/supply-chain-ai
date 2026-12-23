import "server-only";

import { apiClient } from "./api";
import type { Schemas } from "./catalog";

export type Supplier = Schemas["SupplierOut"];
export type SupplierSummary = Schemas["SupplierSummary"];
export type IdentifierField = Schemas["IdentifierField"];
export type CrossRef = Schemas["SupplierProductOut"];

export const SUPPLIER_STATUSES = [
  "draft",
  "pending_approval",
  "approved",
  "rejected",
  "suspended",
  "archived",
] as const;

export async function loadIdentifierFields(): Promise<{
  fields: IdentifierField[];
  version: number;
}> {
  const { data, response } = await apiClient().GET("/api/v1/supplier-identifier-fields");
  const etag = response.headers.get("ETag") ?? '"v0"';
  return { fields: data?.fields ?? [], version: Number(etag.replace(/\D/g, "")) };
}

/** Up to 200 suppliers for pickers (filters, selects). */
export async function loadSupplierOptions(): Promise<SupplierSummary[]> {
  const { data } = await apiClient().GET("/api/v1/suppliers", {
    params: { query: { limit: 200, sort: "code" } },
  });
  return data?.data ?? [];
}
