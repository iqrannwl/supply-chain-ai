import { randomUUID } from "node:crypto";

import Link from "next/link";
import { connection } from "next/server";
import { Suspense } from "react";

import { ActionForm, SubmitButton } from "@/components/action-form";
import { SelectField, TextField } from "@/components/fields";
import { requireSession } from "@/lib/catalog";
import { loadSites } from "@/lib/warehouses";

import { createWarehouse } from "../actions";

async function NewWarehouse() {
  await connection();
  await requireSession("/warehouses/new");
  const sites = await loadSites();
  return (
    // A fresh key per form: a double submit or a retry after a timeout creates one warehouse.
    <ActionForm action={createWarehouse} fields={{ idempotency_key: randomUUID() }}>
      <div className="grid gap-4 sm:grid-cols-2">
        <SelectField
          label="Site"
          name="site_id"
          placeholder="Choose a site"
          options={sites.map((s) => ({ value: s.id, label: `${s.name} (${s.code})` }))}
          required
        />
        <TextField
          label="Code"
          name="code"
          required
          maxLength={32}
          hint="Letters, digits, dots and underscores. Starts every location code; cannot change."
        />
        <TextField label="Name" name="name" required maxLength={200} />
        <TextField
          label="Timezone"
          name="timezone"
          placeholder="Same as the site"
          hint="IANA name, for example America/Chicago."
        />
      </div>
      <div>
        <SubmitButton>Create warehouse</SubmitButton>
      </div>
    </ActionForm>
  );
}

export default function NewWarehousePage() {
  return (
    <>
      <div>
        <Link href="/warehouses" className="text-sm text-zinc-500 hover:underline">
          ← Warehouses
        </Link>
        <h1 className="mt-1 text-2xl font-semibold tracking-tight">New warehouse</h1>
        <p className="text-sm text-zinc-500">
          Receiving, quarantine and transit locations are created with it.
        </p>
      </div>
      <Suspense fallback={<p className="text-sm text-zinc-500">Loading…</p>}>
        <NewWarehouse />
      </Suspense>
    </>
  );
}
