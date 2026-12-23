import { randomUUID } from "node:crypto";

import Link from "next/link";
import { connection } from "next/server";
import { Suspense } from "react";

import { SupplierForm } from "@/components/supplier-form";
import { requireSession } from "@/lib/catalog";
import { loadIdentifierFields } from "@/lib/suppliers";

import { createSupplier } from "../actions";

async function NewSupplier() {
  await connection();
  await requireSession("/suppliers/new");
  const { fields } = await loadIdentifierFields();
  return (
    <SupplierForm
      action={createSupplier}
      identifierFields={fields}
      // A fresh key per form: a double submit or a retry after a timeout creates one supplier.
      idempotencyKey={randomUUID()}
    />
  );
}

export default function NewSupplierPage() {
  return (
    <>
      <div>
        <Link href="/suppliers" className="text-sm text-zinc-500 hover:underline">
          ← Suppliers
        </Link>
        <h1 className="mt-1 text-2xl font-semibold tracking-tight">New supplier</h1>
        <p className="text-sm text-zinc-500">
          Saved as a draft. Submit it for approval from the supplier page.
        </p>
      </div>
      <Suspense fallback={<p className="text-sm text-zinc-500">Loading…</p>}>
        <NewSupplier />
      </Suspense>
    </>
  );
}
