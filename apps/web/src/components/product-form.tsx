"use client";

import { Field, Input, Select } from "@scai/ui";
import { useState } from "react";

import type { AttributeDef, CategoryOption, FormState, Uom } from "@/lib/catalog";

import { ActionForm, SubmitButton, useFieldError } from "./action-form";
import { SelectField, TextareaField, TextField } from "./fields";

type AttributeValues = Record<string, string | boolean>;

export interface ProductDefaults {
  id?: string;
  version?: number;
  sku?: string;
  name?: string;
  description?: string | null;
  category_id?: string;
  base_uom_id?: string;
  attributes?: Record<string, unknown>;
  standard_cost?: string | null;
  standard_cost_currency?: string | null;
  external_ref?: string | null;
}

function AttributeField({
  def,
  value,
  onChange,
}: {
  def: AttributeDef;
  value: string | boolean | undefined;
  onChange: (value: string | boolean | undefined) => void;
}) {
  const id = `attr-${def.key}`;
  const error = useFieldError(`attributes.${def.key}`);
  const label = def.required ? `${def.label} *` : def.label;
  const common = { id, "aria-invalid": error ? true : undefined };
  let control: React.ReactNode;
  if (def.type === "boolean") {
    control = (
      <Select
        {...common}
        value={value === undefined ? "" : String(value)}
        onChange={(e) => onChange(e.target.value === "" ? undefined : e.target.value === "true")}
      >
        <option value="">—</option>
        <option value="true">Yes</option>
        <option value="false">No</option>
      </Select>
    );
  } else if (def.type === "enum") {
    control = (
      <Select
        {...common}
        value={typeof value === "string" ? value : ""}
        onChange={(e) => onChange(e.target.value || undefined)}
      >
        <option value="">—</option>
        {(def.options ?? []).map((o) => (
          <option key={o} value={o}>
            {o}
          </option>
        ))}
      </Select>
    );
  } else {
    control = (
      <Input
        {...common}
        inputMode={def.type === "number" ? "decimal" : undefined}
        value={typeof value === "string" ? value : ""}
        onChange={(e) => onChange(e.target.value || undefined)}
      />
    );
  }
  return (
    <Field label={label} htmlFor={id} error={error}>
      {control}
    </Field>
  );
}

/** Create or edit a product. Attribute fields follow the chosen category's effective schema. */
export function ProductForm({
  action,
  categories,
  uoms,
  defaults = {},
  idempotencyKey,
}: {
  action: (state: FormState, form: FormData) => Promise<FormState>;
  categories: CategoryOption[];
  uoms: Uom[];
  defaults?: ProductDefaults;
  idempotencyKey?: string;
}) {
  const editing = defaults.id !== undefined;
  const [categoryId, setCategoryId] = useState(defaults.category_id ?? "");
  const [values, setValues] = useState<AttributeValues>(() => {
    const initial: AttributeValues = {};
    for (const [k, v] of Object.entries(defaults.attributes ?? {})) {
      if (typeof v === "string" || typeof v === "boolean") initial[k] = v;
    }
    return initial;
  });
  const schema = categories.find((c) => c.id === categoryId)?.attributes ?? [];
  const attributes = Object.fromEntries(
    schema.filter((d) => values[d.key] !== undefined).map((d) => [d.key, values[d.key]]),
  );

  const fields: Record<string, string | number> = { attributes: JSON.stringify(attributes) };
  if (editing) Object.assign(fields, { id: defaults.id ?? "", version: defaults.version ?? 0 });
  if (idempotencyKey) fields.idempotency_key = idempotencyKey;

  return (
    <ActionForm action={action} fields={fields} className="max-w-2xl">
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField
          label="SKU"
          name="sku"
          required
          defaultValue={defaults.sku}
          disabled={editing}
          hint={editing ? "The SKU cannot change." : "Letters, digits and . _ / - (max 64)."}
        />
        <TextField label="Name" name="name" required defaultValue={defaults.name} />
      </div>
      <TextareaField
        label="Description"
        name="description"
        defaultValue={defaults.description ?? ""}
      />
      <div className="grid gap-4 sm:grid-cols-2">
        <SelectField
          label="Category"
          name="category_id"
          required
          placeholder="Choose a category"
          options={categories.map((c) => ({ value: c.id, label: c.label }))}
          value={categoryId}
          onChange={(e) => setCategoryId(e.target.value)}
        />
        <SelectField
          label="Base unit"
          name="base_uom_id"
          required
          placeholder="Choose a unit"
          options={uoms.map((u) => ({ value: u.id, label: `${u.name} (${u.code})` }))}
          defaultValue={defaults.base_uom_id ?? ""}
        />
      </div>
      {schema.length ? (
        <fieldset className="grid gap-4 rounded-md border border-zinc-200 p-4 sm:grid-cols-2 dark:border-zinc-800">
          <legend className="px-1 text-sm font-medium">Attributes</legend>
          {schema.map((def) => (
            <AttributeField
              key={def.key}
              def={def}
              value={values[def.key]}
              onChange={(v) =>
                setValues((prev) => {
                  const next = { ...prev };
                  if (v === undefined) delete next[def.key];
                  else next[def.key] = v;
                  return next;
                })
              }
            />
          ))}
        </fieldset>
      ) : null}
      <div className="grid gap-4 sm:grid-cols-3">
        <TextField
          label="Standard cost"
          name="standard_cost"
          inputMode="decimal"
          defaultValue={defaults.standard_cost ?? ""}
        />
        <TextField
          label="Currency"
          name="standard_cost_currency"
          maxLength={3}
          placeholder="USD"
          defaultValue={defaults.standard_cost_currency ?? ""}
        />
        <TextField
          label="ERP reference"
          name="external_ref"
          defaultValue={defaults.external_ref ?? ""}
        />
      </div>
      <div>
        <SubmitButton>{editing ? "Save changes" : "Create product"}</SubmitButton>
      </div>
    </ActionForm>
  );
}
