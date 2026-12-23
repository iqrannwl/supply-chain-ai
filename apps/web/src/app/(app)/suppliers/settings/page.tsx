import { Card } from "@scai/ui";
import Link from "next/link";
import { connection } from "next/server";
import { Suspense } from "react";

import { IdentifierFieldsForm } from "@/components/identifier-fields-form";
import { requireSession, tenantWidePermissions } from "@/lib/catalog";
import { loadIdentifierFields } from "@/lib/suppliers";

import { saveIdentifierFields } from "../actions";

async function Settings() {
  await connection();
  await requireSession("/suppliers/settings");
  const [{ fields, version }, permissions] = await Promise.all([
    loadIdentifierFields(),
    tenantWidePermissions(),
  ]);
  if (!permissions.has("tenant:configure")) {
    return (
      <p role="alert" className="text-sm text-red-700">
        Only tenant administrators can change identifier fields.
      </p>
    );
  }
  return (
    <Card>
      <IdentifierFieldsForm action={saveIdentifierFields} fields={fields} version={version} />
    </Card>
  );
}

export default function SupplierSettingsPage() {
  return (
    <>
      <div>
        <Link href="/suppliers" className="text-sm text-zinc-500 hover:underline">
          ← Suppliers
        </Link>
        <h1 className="mt-1 text-2xl font-semibold tracking-tight">Supplier identifier fields</h1>
        <p className="max-w-2xl text-sm text-zinc-500">
          Tax and registration numbers your suppliers must provide. Nothing country-specific is
          built in: choose the fields, the countries they apply to, an optional format, and whether
          a matching value should warn about possible duplicate suppliers.
        </p>
      </div>
      <Suspense fallback={<p className="text-sm text-zinc-500">Loading…</p>}>
        <Settings />
      </Suspense>
    </>
  );
}
