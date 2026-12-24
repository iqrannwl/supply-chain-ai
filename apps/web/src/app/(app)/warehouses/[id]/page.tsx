import { randomUUID } from "node:crypto";

import {
  Badge,
  buttonVariants,
  Card,
  CardTitle,
  Input,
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
import { requireSession } from "@/lib/catalog";
import {
  allowedOn,
  childLevels,
  type Level,
  permissionScopes,
  type StorageLocation,
  type Warehouse,
} from "@/lib/warehouses";

import {
  bulkCreateLocations,
  changeLocationStatus,
  changeWarehouseStatus,
  createLocation,
  deleteLocation,
  grantWarehouseRole,
  revokeWarehouseRole,
  updateWarehouse,
} from "../actions";

type Search = Record<string, string | string[] | undefined>;

function one(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value || undefined;
}

function Detail({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-zinc-500">{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

const SYSTEM_LABELS = {
  default_receiving_location: "Receiving",
  default_quarantine_location: "Quarantine",
  transit_location: "Inbound in transit",
} as const;

function levelOptions(levels: Level[]) {
  return levels.map((level) => ({ value: level, label: level }));
}

function LocationRows({
  wh,
  rows,
  canChange,
  browse,
}: {
  wh: Warehouse;
  rows: StorageLocation[];
  canChange: boolean;
  browse: boolean;
}) {
  return (
    <Table>
      <THead>
        <tr>
          <TH>{browse ? "Code" : "Path"}</TH>
          <TH>Level</TH>
          <TH>Name</TH>
          <TH>Inside</TH>
          <TH>Status</TH>
          <TH>
            <span className="sr-only">Actions</span>
          </TH>
        </tr>
      </THead>
      <tbody>
        {rows.map((l) => {
          const fields = { warehouse_id: wh.id, location_id: l.id, version: l.version };
          const canHaveChildren = l.level !== "bin" && !l.system_type;
          return (
            <TRow key={l.id}>
              <TD className="font-mono">
                {canHaveChildren ? (
                  <Link
                    href={`/warehouses/${wh.id}?parent=${l.id}`}
                    className="underline-offset-4 hover:underline"
                  >
                    {browse ? l.code : l.full_path_code}
                  </Link>
                ) : browse ? (
                  l.code
                ) : (
                  l.full_path_code
                )}
                {l.system_type ? (
                  <Badge variant="muted" className="ml-2">
                    system
                  </Badge>
                ) : null}
              </TD>
              <TD>{l.level}</TD>
              <TD>{l.name ?? "—"}</TD>
              <TD>{canHaveChildren ? l.child_count : "—"}</TD>
              <TD>
                <StatusBadge status={l.is_active ? "active" : "inactive"} />
                {l.is_stockable ? null : (
                  <Badge variant="muted" className="ml-2">
                    not stockable
                  </Badge>
                )}
              </TD>
              <TD className="flex flex-wrap justify-end gap-1">
                <Link
                  href={`/warehouses/${wh.id}/locations/${l.id}`}
                  className={buttonVariants({ variant: "ghost", size: "sm" })}
                  aria-label={`Details of ${l.full_path_code}`}
                >
                  Details
                </Link>
                {canChange && !l.system_type ? (
                  <ActionButton
                    action={changeLocationStatus}
                    fields={{ ...fields, action: l.is_active ? "deactivate" : "reactivate" }}
                    variant="ghost"
                    size="sm"
                    aria-label={`${l.is_active ? "Deactivate" : "Reactivate"} ${l.full_path_code}`}
                  >
                    {l.is_active ? "Deactivate" : "Reactivate"}
                  </ActionButton>
                ) : null}
                {canChange && !l.system_type && !l.referenced_at && l.child_count === 0 ? (
                  <ActionButton
                    action={deleteLocation}
                    fields={fields}
                    variant="ghost"
                    size="sm"
                    confirm={`Delete ${l.full_path_code}? Only unused locations can be deleted.`}
                    aria-label={`Delete ${l.full_path_code}`}
                  >
                    Delete
                  </ActionButton>
                ) : null}
              </TD>
            </TRow>
          );
        })}
      </tbody>
    </Table>
  );
}

async function AccessCard({ wh, canAssign }: { wh: Warehouse; canAssign: boolean }) {
  const api = apiClient();
  const [{ data: access }, users, roles] = await Promise.all([
    api.GET("/api/v1/warehouses/{warehouse_id}/access", {
      params: { path: { warehouse_id: wh.id } },
    }),
    canAssign
      ? api.GET("/api/v1/users", { params: { query: { limit: 200 } } })
      : Promise.resolve(null),
    canAssign ? api.GET("/api/v1/roles") : Promise.resolve(null),
  ]);
  if (!access) return null;
  const members = (users?.data?.data ?? []).filter(
    (m) => m.kind === "internal" && m.status === "active",
  );
  const roleOptions = (roles?.data?.data ?? [])
    .filter((r) => r.audience === "internal" && r.permissions.includes("warehouse:read"))
    .map((r) => ({ value: r.code, label: r.name }));
  const scopeLabel = { tenant: "whole tenant", legal_entity: "legal entity", site: "site" };
  return (
    <Card>
      <CardTitle>Who has access</CardTitle>
      <p className="mb-3 text-sm text-zinc-500">
        Roles granted on the whole tenant, this warehouse&apos;s legal entity or site, or the
        warehouse itself.
      </p>
      <ul className="flex flex-col gap-2 text-sm">
        {access.data.map((a) => (
          <li key={a.id} className="flex flex-wrap items-center gap-3">
            <span className="font-medium">{a.display_name}</span>
            <span className="text-zinc-500">{a.email}</span>
            <Badge>{a.role.replace("_", " ")}</Badge>
            <Badge variant="muted">
              {a.scope.type === "warehouse" ? "this warehouse" : scopeLabel[a.scope.type]}
            </Badge>
            {a.member_status !== "active" ? <Badge variant="muted">{a.member_status}</Badge> : null}
            {canAssign && a.scope.type === "warehouse" ? (
              <ActionButton
                action={revokeWarehouseRole}
                fields={{
                  warehouse_id: wh.id,
                  membership_id: a.membership_id,
                  assignment_id: a.id,
                }}
                variant="ghost"
                size="sm"
                aria-label={`Remove ${a.role} from ${a.display_name}`}
              >
                Remove
              </ActionButton>
            ) : null}
          </li>
        ))}
      </ul>
      {canAssign && wh.status !== "archived" ? (
        <ActionForm action={grantWarehouseRole} fields={{ warehouse_id: wh.id }} className="mt-4">
          <div className="grid items-end gap-3 sm:grid-cols-3">
            <SelectField
              label="Person"
              name="membership_id"
              placeholder="Choose a person"
              options={members.map((m) => ({
                value: m.membership_id,
                label: `${m.display_name} (${m.email})`,
              }))}
            />
            <SelectField label="Role" name="role" options={roleOptions} />
            <div>
              <SubmitButton variant="outline">Grant for this warehouse</SubmitButton>
            </div>
          </div>
        </ActionForm>
      ) : null}
    </Card>
  );
}

async function WarehouseDetail({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<Search>;
}) {
  await connection();
  const { id } = await params;
  const search = await searchParams;
  await requireSession(`/warehouses/${id}`);
  const api = apiClient();
  const parentId = one(search.parent);
  const q = one(search.q);
  const [{ data: wh, response }, scopes] = await Promise.all([
    api.GET("/api/v1/warehouses/{warehouse_id}", { params: { path: { warehouse_id: id } } }),
    permissionScopes(),
  ]);
  if (!wh) {
    if (response.status === 404) notFound();
    return (
      <p role="alert" className="text-sm text-red-700">
        The warehouse could not be loaded.
      </p>
    );
  }
  const [listing, parentResult] = await Promise.all([
    api.GET("/api/v1/warehouses/{warehouse_id}/locations", {
      params: {
        path: { warehouse_id: id },
        query: q
          ? { q, limit: 100 }
          : parentId
            ? { parent_id: parentId, limit: 200 }
            : { top_level: true, limit: 200 },
      },
    }),
    parentId
      ? api.GET("/api/v1/warehouses/{warehouse_id}/locations/{location_id}", {
          params: { path: { warehouse_id: id, location_id: parentId } },
        })
      : Promise.resolve(null),
  ]);
  const parent = parentResult?.data ?? null;
  const rows = (listing.data?.data ?? []).filter((l) => q || parentId || !l.system_type);
  const archived = wh.status === "archived";
  const canManage = allowedOn(scopes, "warehouse:manage", wh) && !archived;
  const canChangeLocations = allowedOn(scopes, "location:manage", wh) && !archived;
  const canSeeAccess = scopes.has("user:read");
  const canAssign = allowedOn(scopes, "role:assign", wh);
  const base = { id: wh.id, version: wh.version };
  const levels = childLevels((parent?.level as Level | undefined) ?? null);
  const addTo: Record<string, string> = parent
    ? { warehouse_id: wh.id, parent_id: parent.id }
    : { warehouse_id: wh.id };
  const here = parent ? parent.full_path_code : "the top level";

  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <Link href="/warehouses" className="text-sm text-zinc-500 hover:underline">
            ← Warehouses
          </Link>
          <h1 className="mt-1 flex items-center gap-3 text-2xl font-semibold tracking-tight">
            <span className="font-mono">{wh.code}</span>
            <StatusBadge status={wh.status} />
          </h1>
          <p className="text-zinc-600 dark:text-zinc-400">
            {wh.name} · {wh.site.name} ({wh.site.code}) · {wh.timezone}
          </p>
        </div>
        {canManage ? (
          <div className="flex flex-wrap items-start gap-2">
            {wh.status === "active" ? (
              <ActionButton
                action={changeWarehouseStatus}
                fields={{ ...base, action: "deactivate" }}
                variant="outline"
              >
                Deactivate
              </ActionButton>
            ) : (
              <ActionButton
                action={changeWarehouseStatus}
                fields={{ ...base, action: "reactivate" }}
              >
                Reactivate
              </ActionButton>
            )}
            <ActionButton
              action={changeWarehouseStatus}
              fields={{ ...base, action: "archive" }}
              variant="destructive"
              confirm={`Archive ${wh.code}? Archived warehouses and their locations cannot change again.`}
            >
              Archive
            </ActionButton>
          </div>
        ) : null}
      </div>

      <Card>
        <CardTitle>Details</CardTitle>
        {canManage ? (
          <ActionForm action={updateWarehouse} fields={base}>
            <div className="grid items-end gap-3 sm:grid-cols-3">
              <TextField label="Name" name="name" defaultValue={wh.name} required />
              <TextField label="Timezone" name="timezone" defaultValue={wh.timezone} required />
              <div>
                <SubmitButton variant="outline">Save</SubmitButton>
              </div>
            </div>
          </ActionForm>
        ) : (
          <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-3">
            <Detail label="Name">{wh.name}</Detail>
            <Detail label="Timezone">{wh.timezone}</Detail>
            <Detail label="Site">{wh.site.name}</Detail>
          </dl>
        )}
        <dl className="mt-4 grid gap-x-6 gap-y-3 text-sm sm:grid-cols-3">
          {Object.entries(SYSTEM_LABELS).map(([key, label]) => {
            const loc = wh[key as keyof typeof SYSTEM_LABELS];
            return (
              <Detail key={key} label={label}>
                {loc ? (
                  <Link
                    href={`/warehouses/${wh.id}/locations/${loc.id}`}
                    className="font-mono underline-offset-4 hover:underline"
                  >
                    {loc.full_path_code}
                  </Link>
                ) : (
                  "—"
                )}
              </Detail>
            );
          })}
        </dl>
      </Card>

      <Card>
        <CardTitle>Locations</CardTitle>
        <nav aria-label="Location path" className="mb-3 flex flex-wrap items-center gap-2 text-sm">
          <Link href={`/warehouses/${wh.id}`} className="underline-offset-4 hover:underline">
            Top level
          </Link>
          {parent ? (
            <>
              <span aria-hidden>›</span>
              <span className="font-mono">{parent.full_path_code}</span>
              <Link
                href={
                  parent.parent_id
                    ? `/warehouses/${wh.id}?parent=${parent.parent_id}`
                    : `/warehouses/${wh.id}`
                }
                className={buttonVariants({ variant: "ghost", size: "sm" })}
              >
                Up one level
              </Link>
            </>
          ) : null}
        </nav>
        <form role="search" className="mb-4 flex gap-2" action={`/warehouses/${wh.id}`}>
          <Input
            name="q"
            aria-label="Search locations by path or name"
            placeholder="Search path or name, e.g. A-01-R2"
            defaultValue={q}
            className="max-w-sm"
          />
          <button className={buttonVariants({ variant: "outline" })}>Search</button>
          {q ? (
            <Link href={`/warehouses/${wh.id}`} className={buttonVariants({ variant: "ghost" })}>
              Clear
            </Link>
          ) : null}
        </form>
        {rows.length === 0 ? (
          <p className="text-sm text-zinc-500">
            {q ? "No locations match." : `Nothing inside ${here} yet.`}
          </p>
        ) : (
          <LocationRows wh={wh} rows={rows} canChange={canChangeLocations} browse={!q} />
        )}
        {canChangeLocations && !q && levels.length > 0 && (!parent || parent.is_active) ? (
          <div className="mt-6 grid gap-6 lg:grid-cols-2">
            <ActionForm
              action={createLocation}
              fields={{ ...addTo, idempotency_key: randomUUID() }}
            >
              <h3 className="text-sm font-medium">Add a location to {here}</h3>
              <div className="grid items-end gap-3 sm:grid-cols-3">
                <SelectField label="Level" name="level" options={levelOptions(levels)} />
                <TextField label="Code" name="code" required maxLength={32} />
                <TextField label="Name (optional)" name="name" />
              </div>
              <div>
                <SubmitButton variant="outline">Add location</SubmitButton>
              </div>
            </ActionForm>
            <ActionForm
              action={bulkCreateLocations}
              fields={{ ...addTo, idempotency_key: randomUUID() }}
            >
              <h3 className="text-sm font-medium">Add numbered locations to {here}</h3>
              <div className="grid items-end gap-3 sm:grid-cols-5">
                <SelectField
                  label="Level"
                  name="level"
                  options={levelOptions(levels)}
                  defaultValue={levels.at(-1)}
                />
                <TextField label="Prefix" name="prefix" placeholder="B" maxLength={16} />
                <TextField label="From" name="start" type="number" min={0} defaultValue={1} />
                <TextField label="To" name="end" type="number" min={0} defaultValue={10} />
                <TextField
                  label="Digits"
                  name="width"
                  type="number"
                  min={1}
                  max={5}
                  defaultValue={2}
                />
              </div>
              <p className="text-xs text-zinc-500">
                Up to 200 at once, all or nothing. Prefix B, 1 to 10, 2 digits gives B01 to B10.
              </p>
              <div>
                <SubmitButton variant="outline">Add locations</SubmitButton>
              </div>
            </ActionForm>
          </div>
        ) : null}
      </Card>

      {canSeeAccess ? <AccessCard wh={wh} canAssign={canAssign} /> : null}
    </>
  );
}

export default function WarehousePage({ params, searchParams }: PageProps<"/warehouses/[id]">) {
  return (
    <Suspense fallback={<p className="text-sm text-zinc-500">Loading warehouse…</p>}>
      <WarehouseDetail params={params} searchParams={searchParams} />
    </Suspense>
  );
}
