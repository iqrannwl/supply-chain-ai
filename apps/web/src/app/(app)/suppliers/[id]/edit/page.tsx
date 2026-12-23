import Link from "next/link";
import { notFound } from "next/navigation";
import { connection } from "next/server";
import { Suspense } from "react";

import { SupplierForm } from "@/components/supplier-form";
import { apiClient } from "@/lib/api";
import { requireSession } from "@/lib/catalog";
import { loadIdentifierFields } from "@/lib/suppliers";

import { updateSupplier } from "../../actions";

async function EditSupplier({ params }: { params: Promise<{ id: string }> }) {
  await connection();
  const { id } = await params;
  await requireSession(`/suppliers/${id}/edit`);
  const [{ data: s }, { fields }] = await Promise.all([
    apiClient().GET("/api/v1/suppliers/{supplier_id}", { params: { path: { supplier_id: id } } }),
    loadIdentifierFields(),
  ]);
  if (!s) notFound();
  return (
    <>
      <div>
        <Link href={`/suppliers/${id}`} className="text-sm text-zinc-500 hover:underline">
          ← {s.code}
        </Link>
        <h1 className="mt-1 text-2xl font-semibold tracking-tight">Edit {s.code}</h1>
      </div>
      <SupplierForm action={updateSupplier} identifierFields={fields} defaults={s} />
    </>
  );
}

export default function EditSupplierPage({ params }: PageProps<"/suppliers/[id]/edit">) {
  return (
    <Suspense fallback={<p className="text-sm text-zinc-500">Loading…</p>}>
      <EditSupplier params={params} />
    </Suspense>
  );
}
