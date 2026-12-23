import Link from "next/link";
import { notFound } from "next/navigation";
import { connection } from "next/server";
import { Suspense } from "react";

import { ProductForm } from "@/components/product-form";
import { apiClient } from "@/lib/api";
import { categoryOptions, loadCategories, loadUoms, requireSession } from "@/lib/catalog";

import { updateProduct } from "../../../actions";

async function EditProduct({ params }: { params: Promise<{ id: string }> }) {
  await connection();
  const { id } = await params;
  await requireSession(`/catalog/products/${id}/edit`);
  const [{ data: product }, categories, uoms] = await Promise.all([
    apiClient().GET("/api/v1/products/{product_id}", { params: { path: { product_id: id } } }),
    loadCategories(),
    loadUoms(),
  ]);
  if (!product) notFound();
  return (
    <>
      <div>
        <Link href={`/catalog/products/${id}`} className="text-sm text-zinc-500 hover:underline">
          ← {product.sku}
        </Link>
        <h1 className="mt-1 text-2xl font-semibold tracking-tight">Edit {product.sku}</h1>
      </div>
      <ProductForm
        action={updateProduct}
        categories={categoryOptions(categories)}
        uoms={uoms}
        defaults={{
          id: product.id,
          version: product.version,
          sku: product.sku,
          name: product.name,
          description: product.description,
          category_id: product.category.id,
          base_uom_id: product.base_uom.id,
          attributes: product.attributes,
          standard_cost: product.standard_cost,
          standard_cost_currency: product.standard_cost_currency,
          external_ref: product.external_ref,
        }}
      />
    </>
  );
}

export default function EditProductPage({ params }: PageProps<"/catalog/products/[id]/edit">) {
  return (
    <Suspense fallback={<p className="text-sm text-zinc-500">Loading…</p>}>
      <EditProduct params={params} />
    </Suspense>
  );
}
