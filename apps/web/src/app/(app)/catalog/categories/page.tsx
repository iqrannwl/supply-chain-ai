import { Badge, Card, CardTitle, Table, TD, TH, THead, TRow } from "@scai/ui";
import { connection } from "next/server";
import { Suspense } from "react";

import { ActionButton } from "@/components/action-form";
import { CategoryForm } from "@/components/category-form";
import {
  categoryOptions,
  loadCategories,
  requireSession,
  tenantWidePermissions,
} from "@/lib/catalog";

import { archiveCategory, createCategory } from "../actions";

async function Categories() {
  await connection();
  await requireSession("/catalog/categories");
  const [categories, permissions] = await Promise.all([loadCategories(), tenantWidePermissions()]);
  const canManage = permissions.has("catalog:manage");
  return (
    <>
      <Card>
        <Table>
          <THead>
            <tr>
              <TH>Category</TH>
              <TH>Code</TH>
              <TH>Own attributes</TH>
              <TH />
            </tr>
          </THead>
          <tbody>
            {categories.map((c) => (
              <TRow key={c.id}>
                <TD style={{ paddingLeft: `${0.75 + c.depth * 1.25}rem` }}>{c.name}</TD>
                <TD className="font-mono">{c.code}</TD>
                <TD className="flex flex-wrap gap-1">
                  {c.attribute_schema.map((a) => (
                    <Badge key={a.key} variant="muted">
                      {a.label}
                      {a.required ? " *" : ""}
                    </Badge>
                  ))}
                </TD>
                <TD className="text-right">
                  {canManage ? (
                    <ActionButton
                      action={archiveCategory}
                      fields={{ id: c.id, version: c.version }}
                      variant="ghost"
                      size="sm"
                      confirm={`Archive ${c.name}?`}
                    >
                      Archive
                    </ActionButton>
                  ) : null}
                </TD>
              </TRow>
            ))}
          </tbody>
        </Table>
      </Card>
      {canManage ? (
        <Card>
          <CardTitle>New category</CardTitle>
          <CategoryForm action={createCategory} parents={categoryOptions(categories)} />
        </Card>
      ) : null}
    </>
  );
}

export default function CategoriesPage() {
  return (
    <>
      <h1 className="text-2xl font-semibold tracking-tight">Categories</h1>
      <p className="text-sm text-zinc-600 dark:text-zinc-400">
        Subcategories inherit their parents’ attributes. A category cannot be archived while
        products use it.
      </p>
      <Suspense fallback={<p className="text-sm text-zinc-500">Loading categories…</p>}>
        <Categories />
      </Suspense>
    </>
  );
}
