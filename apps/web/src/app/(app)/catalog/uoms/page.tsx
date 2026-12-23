import { Card, CardTitle, Table, TD, TH, THead, TRow } from "@scai/ui";
import { connection } from "next/server";
import { Suspense } from "react";

import { ActionForm, SubmitButton } from "@/components/action-form";
import { SelectField, TextField } from "@/components/fields";
import { loadUoms, requireSession, tenantWidePermissions } from "@/lib/catalog";

import { createUom } from "../actions";

const PLACES = [0, 1, 2, 3, 4, 5, 6].map((n) => ({ value: String(n), label: String(n) }));

async function Uoms() {
  await connection();
  await requireSession("/catalog/uoms");
  const [uoms, permissions] = await Promise.all([loadUoms(), tenantWidePermissions()]);
  return (
    <>
      <Card>
        <Table>
          <THead>
            <tr>
              <TH>Code</TH>
              <TH>Name</TH>
              <TH>Decimal places</TH>
            </tr>
          </THead>
          <tbody>
            {uoms.map((u) => (
              <TRow key={u.id}>
                <TD className="font-mono">{u.code}</TD>
                <TD>{u.name}</TD>
                <TD>{u.decimal_places}</TD>
              </TRow>
            ))}
          </tbody>
        </Table>
      </Card>
      {permissions.has("catalog:manage") ? (
        <Card>
          <CardTitle>New unit</CardTitle>
          <ActionForm action={createUom} className="max-w-xl">
            <div className="grid items-end gap-3 sm:grid-cols-4">
              <TextField label="Code" name="code" required />
              <TextField label="Name" name="name" required className="sm:col-span-2" />
              <SelectField label="Decimal places" name="decimal_places" options={PLACES} />
            </div>
            <div>
              <SubmitButton>Create unit</SubmitButton>
            </div>
          </ActionForm>
        </Card>
      ) : null}
    </>
  );
}

export default function UomsPage() {
  return (
    <>
      <h1 className="text-2xl font-semibold tracking-tight">Units of measure</h1>
      <Suspense fallback={<p className="text-sm text-zinc-500">Loading units…</p>}>
        <Uoms />
      </Suspense>
    </>
  );
}
