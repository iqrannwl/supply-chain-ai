import { Alert, Badge, Card, CardTitle } from "@scai/ui";
import Link from "next/link";
import { notFound } from "next/navigation";
import { connection } from "next/server";
import { Suspense } from "react";

import { ActionButton, ActionForm, SubmitButton } from "@/components/action-form";
import { SelectField, TextareaField, TextField } from "@/components/fields";
import { StatusBadge } from "@/components/status-badge";
import { apiClient } from "@/lib/api";
import { requireSession } from "@/lib/catalog";
import {
  allowedOn,
  attributeLines,
  type Level,
  loadLocationOptions,
  parentLevels,
  permissionScopes,
} from "@/lib/warehouses";

import { changeLocationStatus, deleteLocation, updateLocation } from "../../../actions";

function Detail({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-zinc-500">{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

async function LocationDetail({
  params,
  searchParams,
}: {
  params: Promise<{ id: string; locationId: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  await connection();
  const { id, locationId } = await params;
  const saved = (await searchParams).saved === "1";
  await requireSession(`/warehouses/${id}/locations/${locationId}`);
  const api = apiClient();
  const [{ data: wh, response }, { data: loc }, scopes] = await Promise.all([
    api.GET("/api/v1/warehouses/{warehouse_id}", { params: { path: { warehouse_id: id } } }),
    api.GET("/api/v1/warehouses/{warehouse_id}/locations/{location_id}", {
      params: { path: { warehouse_id: id, location_id: locationId } },
    }),
    permissionScopes(),
  ]);
  if (!wh || !loc) {
    if (response.status === 404 || (wh && !loc)) notFound();
    return (
      <p role="alert" className="text-sm text-red-700">
        The location could not be loaded.
      </p>
    );
  }
  const canChange = allowedOn(scopes, "location:manage", wh) && wh.status !== "archived";
  const system = Boolean(loc.system_type);
  const fixed = system || Boolean(loc.referenced_at);
  const parents =
    canChange && !fixed ? await loadLocationOptions(id, parentLevels(loc.level as Level)) : [];
  const back = loc.parent_id ? `/warehouses/${id}?parent=${loc.parent_id}` : `/warehouses/${id}`;
  const fields = { warehouse_id: id, location_id: loc.id, version: loc.version };

  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <Link href={back} className="text-sm text-zinc-500 hover:underline">
            ← {wh.code} locations
          </Link>
          <h1 className="mt-1 flex items-center gap-3 text-2xl font-semibold tracking-tight">
            <span className="font-mono">{loc.full_path_code}</span>
            <StatusBadge status={loc.is_active ? "active" : "inactive"} />
            {system ? <Badge variant="muted">system: {loc.system_type}</Badge> : null}
          </h1>
          <p className="text-zinc-600 dark:text-zinc-400">
            {loc.level}
            {loc.name ? ` · ${loc.name}` : ""}
          </p>
        </div>
        {canChange && !system ? (
          <div className="flex flex-wrap items-start gap-2">
            <ActionButton
              action={changeLocationStatus}
              fields={{ ...fields, action: loc.is_active ? "deactivate" : "reactivate" }}
              variant="outline"
            >
              {loc.is_active ? "Deactivate" : "Reactivate"}
            </ActionButton>
            {!loc.referenced_at && loc.child_count === 0 ? (
              <ActionButton
                action={deleteLocation}
                fields={{ ...fields, return_to: back }}
                variant="destructive"
                confirm={`Delete ${loc.full_path_code}? Only unused locations can be deleted.`}
              >
                Delete
              </ActionButton>
            ) : null}
          </div>
        ) : null}
      </div>

      {saved ? <Alert variant="success">Saved.</Alert> : null}
      {loc.referenced_at ? (
        <Alert>
          Inventory has used this location, so its code and place are fixed. It can still be
          renamed, described and deactivated when empty.
        </Alert>
      ) : null}

      <Card>
        <CardTitle>Details</CardTitle>
        <dl className="mb-4 grid gap-x-6 gap-y-3 text-sm sm:grid-cols-4">
          <Detail label="Level">{loc.level}</Detail>
          <Detail label="Stock can be posted here">{loc.is_stockable ? "Yes" : "No"}</Detail>
          <Detail label="Locations inside">{loc.child_count}</Detail>
          <Detail label="First used by inventory">
            {loc.referenced_at ? new Date(loc.referenced_at).toLocaleString() : "Never"}
          </Detail>
        </dl>
        {canChange ? (
          <ActionForm action={updateLocation} fields={fields}>
            <div className="grid gap-3 sm:grid-cols-3">
              {fixed ? null : (
                <>
                  <TextField
                    label="Code"
                    name="code"
                    defaultValue={loc.code}
                    required
                    maxLength={32}
                    hint="Renaming or moving updates every path below it."
                  />
                  <SelectField
                    label="Inside"
                    name="parent_id"
                    defaultValue={loc.parent_id ?? ""}
                    placeholder={`Top level of ${wh.code}`}
                    options={parents.map((p) => ({
                      value: p.id,
                      label: `${p.full_path_code} (${p.level})`,
                    }))}
                  />
                </>
              )}
              <TextField label="Name" name="name" defaultValue={loc.name ?? ""} />
            </div>
            {system ? null : (
              <label className="flex items-center gap-2 text-sm">
                <input type="hidden" name="is_stockable_shown" value="1" />
                <input type="checkbox" name="is_stockable" defaultChecked={loc.is_stockable} />
                Stock can be posted here
              </label>
            )}
            <TextareaField
              label="Attributes (one key = value per line)"
              name="attributes"
              rows={4}
              defaultValue={attributeLines(loc.attributes)}
              placeholder={"temp_zone = chilled\nmax_pallets = 4"}
            />
            <div>
              <SubmitButton>Save location</SubmitButton>
            </div>
          </ActionForm>
        ) : (
          <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-3">
            {Object.entries(loc.attributes).map(([key, value]) => (
              <Detail key={key} label={key}>
                {String(value)}
              </Detail>
            ))}
          </dl>
        )}
      </Card>
    </>
  );
}

export default function LocationPage({
  params,
  searchParams,
}: PageProps<"/warehouses/[id]/locations/[locationId]">) {
  return (
    <Suspense fallback={<p className="text-sm text-zinc-500">Loading location…</p>}>
      <LocationDetail params={params} searchParams={searchParams} />
    </Suspense>
  );
}
