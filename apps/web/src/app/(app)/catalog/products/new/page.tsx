import { randomUUID } from "node:crypto";

import Link from "next/link";
import { connection } from "next/server";
import { Suspense } from "react";

import { ProductForm } from "@/components/product-form";
import { categoryOptions, loadCategories, loadUoms, requireSession } from "@/lib/catalog";

import { createProduct } from "../../actions";

async function NewProduct() {
  await connection();
  await requireSession("/catalog/products/new");
  const [categories, uoms] = await Promise.all([loadCategories(), loadUoms()]);
  return (
    <ProductForm
      action={createProduct}
      categories={categoryOptions(categories)}
      uoms={uoms}
      // A fresh key per form: a double submit or a retry after a timeout creates one product.
      idempotencyKey={randomUUID()}
    />
  );
}

export default function NewProductPage() {
  return (
    <>
      <div>
        <Link href="/catalog/products" className="text-sm text-zinc-500 hover:underline">
          ← Products
        </Link>
        <h1 className="mt-1 text-2xl font-semibold tracking-tight">New product</h1>
      </div>
      <Suspense fallback={<p className="text-sm text-zinc-500">Loading…</p>}>
        <NewProduct />
      </Suspense>
    </>
  );
}
