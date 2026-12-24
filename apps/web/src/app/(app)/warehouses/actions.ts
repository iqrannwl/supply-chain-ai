"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { apiClient } from "@/lib/api";
import { type FormState, problemState } from "@/lib/catalog";

/**
 * Server actions for the warehouse screens. They run on the server with the user's session token;
 * the API decides every rule and permission, these only shape requests and errors.
 */

function text(form: FormData, name: string): string {
  const value = form.get(name);
  return typeof value === "string" ? value.trim() : "";
}

function optional(form: FormData, name: string): string | null {
  return text(form, name) || null;
}

function ifMatch(form: FormData) {
  return { "If-Match": `"v${text(form, "version")}"` };
}

function idempotency(form: FormData) {
  return { "Idempotency-Key": text(form, "idempotency_key") || null };
}

type AttributeValue = string | number | boolean;

/** `key = value` lines → attributes. Whole numbers and true/false keep their type. */
function parseAttributes(raw: string): Record<string, AttributeValue> | string {
  const result: Record<string, AttributeValue> = {};
  for (const line of raw.split("\n")) {
    if (!line.trim()) continue;
    const at = line.indexOf("=");
    if (at < 1) return `"${line.trim()}" is not a key = value line`;
    const key = line.slice(0, at).trim();
    const value = line.slice(at + 1).trim();
    if (value === "true" || value === "false") result[key] = value === "true";
    else if (/^-?\d{1,12}$/.test(value)) result[key] = Number(value);
    else result[key] = value;
  }
  return result;
}

function warehousePath(id: string) {
  return `/warehouses/${id}`;
}

// ---- warehouses --------------------------------------------------------------------------------

export async function createWarehouse(_: FormState, form: FormData): Promise<FormState> {
  const { data, error, response } = await apiClient().POST("/api/v1/warehouses", {
    params: { header: idempotency(form) },
    body: {
      site_id: text(form, "site_id"),
      code: text(form, "code").toUpperCase(),
      name: text(form, "name"),
      timezone: optional(form, "timezone"),
    },
  });
  if (!data) return problemState(error, response.status);
  redirect(warehousePath(data.id));
}

export async function updateWarehouse(_: FormState, form: FormData): Promise<FormState> {
  const id = text(form, "id");
  const { data, error, response } = await apiClient().PATCH("/api/v1/warehouses/{warehouse_id}", {
    params: { path: { warehouse_id: id }, header: ifMatch(form) },
    body: { name: text(form, "name"), timezone: text(form, "timezone") },
  });
  if (!data) return problemState(error, response.status);
  revalidatePath(warehousePath(id));
  return { ok: true, message: "Saved." };
}

const STATUS_PATHS = {
  deactivate: "/api/v1/warehouses/{warehouse_id}:deactivate",
  reactivate: "/api/v1/warehouses/{warehouse_id}:reactivate",
  archive: "/api/v1/warehouses/{warehouse_id}:archive",
} as const;

export async function changeWarehouseStatus(_: FormState, form: FormData): Promise<FormState> {
  const id = text(form, "id");
  const action = text(form, "action") as keyof typeof STATUS_PATHS;
  if (!(action in STATUS_PATHS)) return { message: "Unknown action." };
  const { data, error, response } = await apiClient().POST(STATUS_PATHS[action], {
    params: { path: { warehouse_id: id }, header: ifMatch(form) },
  });
  if (!data) return problemState(error, response.status);
  revalidatePath(warehousePath(id));
  return { ok: true };
}

// ---- locations ---------------------------------------------------------------------------------

export async function createLocation(_: FormState, form: FormData): Promise<FormState> {
  const id = text(form, "warehouse_id");
  const { data, error, response } = await apiClient().POST(
    "/api/v1/warehouses/{warehouse_id}/locations",
    {
      params: { path: { warehouse_id: id }, header: idempotency(form) },
      body: {
        parent_id: optional(form, "parent_id"),
        level: text(form, "level") as "zone" | "aisle" | "rack" | "bin",
        code: text(form, "code"),
        name: optional(form, "name"),
      },
    },
  );
  if (!data) return problemState(error, response.status);
  revalidatePath(warehousePath(id));
  return { ok: true, message: `${data.full_path_code} added.` };
}

export async function bulkCreateLocations(_: FormState, form: FormData): Promise<FormState> {
  const id = text(form, "warehouse_id");
  const { data, error, response } = await apiClient().POST(
    "/api/v1/warehouses/{warehouse_id}/locations:bulk-create",
    {
      params: { path: { warehouse_id: id }, header: idempotency(form) },
      body: {
        parent_id: optional(form, "parent_id"),
        level: text(form, "level") as "zone" | "aisle" | "rack" | "bin",
        prefix: text(form, "prefix"),
        start: Number(text(form, "start")),
        end: Number(text(form, "end")),
        width: Number(text(form, "width") || "2"),
      },
    },
  );
  if (!data) {
    const state = problemState(error, response.status);
    if (response.status === 400 && !Object.keys(state.fields ?? {}).length) {
      state.message = "Check the range: at most 200 locations, and end must not be below start.";
    }
    return state;
  }
  revalidatePath(warehousePath(id));
  const first = data.data[0]?.code;
  const last = data.data.at(-1)?.code;
  return { ok: true, message: `${data.data.length} locations added (${first} to ${last}).` };
}

export async function updateLocation(_: FormState, form: FormData): Promise<FormState> {
  const id = text(form, "warehouse_id");
  const locationId = text(form, "location_id");
  const attributes = parseAttributes(text(form, "attributes"));
  if (typeof attributes === "string") return { fields: { attributes }, message: attributes };
  const body: Record<string, unknown> = {
    name: optional(form, "name"),
    attributes,
  };
  if (form.has("code")) body.code = text(form, "code");
  if (form.has("parent_id")) body.parent_id = optional(form, "parent_id");
  if (form.has("is_stockable_shown")) body.is_stockable = text(form, "is_stockable") === "on";
  const { data, error, response } = await apiClient().PATCH(
    "/api/v1/warehouses/{warehouse_id}/locations/{location_id}",
    {
      params: { path: { warehouse_id: id, location_id: locationId }, header: ifMatch(form) },
      body,
    },
  );
  if (!data) return problemState(error, response.status);
  revalidatePath(warehousePath(id));
  redirect(`${warehousePath(id)}/locations/${locationId}?saved=1`);
}

const LOCATION_PATHS = {
  deactivate: "/api/v1/warehouses/{warehouse_id}/locations/{location_id}:deactivate",
  reactivate: "/api/v1/warehouses/{warehouse_id}/locations/{location_id}:reactivate",
} as const;

export async function changeLocationStatus(_: FormState, form: FormData): Promise<FormState> {
  const id = text(form, "warehouse_id");
  const action = text(form, "action") as keyof typeof LOCATION_PATHS;
  if (!(action in LOCATION_PATHS)) return { message: "Unknown action." };
  const { data, error, response } = await apiClient().POST(LOCATION_PATHS[action], {
    params: {
      path: { warehouse_id: id, location_id: text(form, "location_id") },
      header: ifMatch(form),
    },
  });
  if (!data) return problemState(error, response.status);
  revalidatePath(warehousePath(id), "layout");
  return { ok: true };
}

export async function deleteLocation(_: FormState, form: FormData): Promise<FormState> {
  const id = text(form, "warehouse_id");
  const { error, response } = await apiClient().DELETE(
    "/api/v1/warehouses/{warehouse_id}/locations/{location_id}",
    {
      params: {
        path: { warehouse_id: id, location_id: text(form, "location_id") },
        header: ifMatch(form),
      },
    },
  );
  if (response.status !== 204) return problemState(error, response.status);
  const back = text(form, "return_to");
  if (back) redirect(back);
  revalidatePath(warehousePath(id));
  return { ok: true };
}

// ---- access ------------------------------------------------------------------------------------

export async function grantWarehouseRole(_: FormState, form: FormData): Promise<FormState> {
  const id = text(form, "warehouse_id");
  const member = text(form, "membership_id");
  if (!member)
    return { fields: { membership_id: "Choose a person." }, message: "Choose a person." };
  const { data, error, response } = await apiClient().POST(
    "/api/v1/users/{membership_id}/role-assignments",
    {
      params: { path: { membership_id: member } },
      body: { role: text(form, "role"), scope_type: "warehouse", scope_id: id },
    },
  );
  if (!data) return problemState(error, response.status);
  revalidatePath(warehousePath(id));
  return {
    ok: true,
    message: response.status === 200 ? "They already had this role." : "Granted.",
  };
}

export async function revokeWarehouseRole(_: FormState, form: FormData): Promise<FormState> {
  const id = text(form, "warehouse_id");
  const { error, response } = await apiClient().DELETE(
    "/api/v1/users/{membership_id}/role-assignments/{assignment_id}",
    {
      params: {
        path: {
          membership_id: text(form, "membership_id"),
          assignment_id: text(form, "assignment_id"),
        },
      },
    },
  );
  if (response.status !== 204) return problemState(error, response.status);
  revalidatePath(warehousePath(id));
  return { ok: true };
}
