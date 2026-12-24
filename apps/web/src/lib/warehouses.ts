import "server-only";

import { apiClient } from "./api";
import type { Schemas } from "./catalog";

export type Warehouse = Schemas["WarehouseOut"];
export type StorageLocation = Schemas["LocationOut"];
export type Site = Schemas["SiteOut"];
type ScopeOut = Schemas["ScopeOut"];

export const WAREHOUSE_STATUSES = ["active", "inactive", "archived"] as const;
export const LEVELS = ["zone", "aisle", "rack", "bin"] as const;
export type Level = (typeof LEVELS)[number];
const RANK: Record<Level, number> = { zone: 1, aisle: 2, rack: 3, bin: 4 };

/** Levels that may sit directly inside a location of `parent` (or at the top level). */
export function childLevels(parent: Level | null): Level[] {
  return LEVELS.filter((level) => !parent || RANK[level] > RANK[parent]);
}

/** Levels that may contain a location of `child`. */
export function parentLevels(child: Level): Level[] {
  return LEVELS.filter((level) => RANK[level] < RANK[child]);
}

/** Every permission with the scopes it is granted on. */
export async function permissionScopes(): Promise<Map<string, ScopeOut[]>> {
  const { data } = await apiClient().GET("/api/v1/me/permissions");
  return new Map((data?.data ?? []).map((grant) => [grant.permission, grant.scopes]));
}

/**
 * Whether a permission's scopes cover this warehouse (tenant, its legal entity, its site or the
 * warehouse). UI gating only: the API checks every request.
 */
export function allowedOn(
  scopes: Map<string, ScopeOut[]>,
  permission: string,
  wh: Pick<Warehouse, "id" | "legal_entity_id" | "site">,
): boolean {
  return (scopes.get(permission) ?? []).some(
    (s) =>
      s.type === "tenant" ||
      (s.type === "legal_entity" && s.id === wh.legal_entity_id) ||
      (s.type === "site" && s.id === wh.site.id) ||
      (s.type === "warehouse" && s.id === wh.id),
  );
}

/** Whether the user can add warehouses somewhere (a grant above warehouse level). */
export function canCreateWarehouses(scopes: Map<string, ScopeOut[]>): boolean {
  return (scopes.get("warehouse:manage") ?? []).some((s) => s.type !== "warehouse");
}

export async function loadSites(): Promise<Site[]> {
  const { data } = await apiClient().GET("/api/v1/sites", { params: { query: { limit: 200 } } });
  return (data?.data ?? []).filter((s) => s.status === "active");
}

/** Up to 200 locations of a warehouse, for pickers. */
export async function loadLocationOptions(
  warehouseId: string,
  levels: Level[],
): Promise<StorageLocation[]> {
  if (levels.length === 0) return [];
  const { data } = await apiClient().GET("/api/v1/warehouses/{warehouse_id}/locations", {
    params: {
      path: { warehouse_id: warehouseId },
      query: { level: levels, is_active: true, limit: 200 },
    },
  });
  return (data?.data ?? []).filter((l) => !l.system_type);
}

/** Attributes as editable `key = value` lines. */
export function attributeLines(attributes: StorageLocation["attributes"]): string {
  return Object.entries(attributes)
    .map(([key, value]) => `${key} = ${String(value)}`)
    .join("\n");
}
