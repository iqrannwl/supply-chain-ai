import "server-only";

import type { components } from "@scai/api-client";
import { redirect } from "next/navigation";

import { apiClient } from "./api";
import { currentSession } from "./auth/session";

export type Schemas = components["schemas"];
export type Product = Schemas["ProductOut"];
export type ProductSummary = Schemas["ProductSummary"];
export type Category = Schemas["CategoryOut"];
export type Uom = Schemas["UomOut"];
export type AttributeDef = Schemas["AttributeDef"];

/** Categories with their inherited attributes resolved, for forms. */
export interface CategoryOption {
  id: string;
  label: string;
  depth: number;
  attributes: AttributeDef[];
}

/** Redirects to sign-in when there is no session. */
export async function requireSession(returnTo: string): Promise<void> {
  if (!(await currentSession())) redirect(`/auth/login?returnTo=${encodeURIComponent(returnTo)}`);
}

/**
 * Permissions granted tenant-wide. Catalog writes need a tenant-wide grant, so buttons are shown
 * only for these. This is UI gating only: the API checks every request.
 */
export async function tenantWidePermissions(): Promise<Set<string>> {
  const { data } = await apiClient().GET("/api/v1/me/permissions");
  return new Set(
    (data?.data ?? [])
      .filter((grant) => grant.scopes.some((scope) => scope.type === "tenant"))
      .map((grant) => grant.permission),
  );
}

/** Every permission the user has, in any scope (for read-only gating). */
export async function allPermissions(): Promise<Set<string>> {
  const { data } = await apiClient().GET("/api/v1/me/permissions");
  return new Set((data?.data ?? []).map((grant) => grant.permission));
}

export async function loadUoms(): Promise<Uom[]> {
  const { data } = await apiClient().GET("/api/v1/uoms", { params: { query: { limit: 200 } } });
  return data?.data ?? [];
}

export async function loadCategories(includeArchived = false): Promise<Category[]> {
  const all: Category[] = [];
  let cursor: string | undefined;
  for (let page = 0; page < 10; page += 1) {
    const { data } = await apiClient().GET("/api/v1/categories", {
      params: { query: { limit: 200, include_archived: includeArchived, cursor } },
    });
    if (!data) break;
    all.push(...data.data);
    if (!data.page.next_cursor) break;
    cursor = data.page.next_cursor;
  }
  return all;
}

/** Resolve inherited attributes from the (depth-first) category list. */
export function categoryOptions(categories: Category[]): CategoryOption[] {
  const byId = new Map(categories.map((c) => [c.id, c]));
  const effective = (c: Category): AttributeDef[] => {
    const parent = c.parent_id ? byId.get(c.parent_id) : undefined;
    return [...(parent ? effective(parent) : []), ...c.attribute_schema];
  };
  return categories
    .filter((c) => c.status === "active")
    .map((c) => ({
      id: c.id,
      label: `${"— ".repeat(c.depth)}${c.name} (${c.code})`,
      depth: c.depth,
      attributes: effective(c),
    }));
}

// ---- form state shared by server actions and client forms --------------------------------------

export interface FormState {
  ok?: boolean;
  message?: string;
  fields?: Record<string, string>;
  /** The API's problem code, e.g. POSSIBLE_DUPLICATE. */
  code?: string;
}

interface Problem {
  title?: string;
  detail?: string | null;
  code?: string;
  errors?: { field: string; message: string }[] | null;
}

/** Turn an API problem response into a form state with per-field messages. */
export function problemState(error: unknown, status: number): FormState {
  if (status === 401) return { message: "Your session has ended. Sign in again to continue." };
  if (status === 403) return { message: "You do not have permission to make this change." };
  if (status === 412) {
    return { message: "Someone else changed this record. Reload the page and try again." };
  }
  const problem = (error ?? {}) as Problem;
  const fields: Record<string, string> = {};
  for (const e of problem.errors ?? []) fields[e.field] = e.message;
  const message =
    problem.detail ??
    (Object.keys(fields).length ? "Check the highlighted fields." : problem.title) ??
    "The change could not be saved.";
  return { message, fields, code: problem.code };
}
