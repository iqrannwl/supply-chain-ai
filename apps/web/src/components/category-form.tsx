"use client";

import { Button, Input, Select } from "@scai/ui";
import { useState } from "react";

import type { CategoryOption, FormState } from "@/lib/catalog";

import { ActionForm, SubmitButton } from "./action-form";
import { FieldMessage, SelectField, TextField } from "./fields";

interface Row {
  key: string;
  label: string;
  type: "text" | "number" | "boolean" | "enum";
  required: boolean;
  options: string;
}

const EMPTY: Row = { key: "", label: "", type: "text", required: false, options: "" };

/** Create a category with its own attributes (children inherit their parents'). */
export function CategoryForm({
  action,
  parents,
}: {
  action: (state: FormState, form: FormData) => Promise<FormState>;
  parents: CategoryOption[];
}) {
  const [rows, setRows] = useState<Row[]>([]);
  const schema = rows
    .filter((r) => r.key)
    .map((r) => ({
      key: r.key,
      label: r.label || r.key,
      type: r.type,
      required: r.required,
      ...(r.type === "enum"
        ? {
            options: r.options
              .split(",")
              .map((o) => o.trim())
              .filter(Boolean),
          }
        : {}),
    }));
  const update = (i: number, patch: Partial<Row>) =>
    setRows((prev) => prev.map((r, j) => (j === i ? { ...r, ...patch } : r)));

  return (
    <ActionForm action={action} fields={{ attribute_schema: JSON.stringify(schema) }}>
      <div className="grid gap-4 sm:grid-cols-3">
        <TextField label="Code" name="code" required />
        <TextField label="Name" name="name" required />
        <SelectField
          label="Parent"
          name="parent_id"
          placeholder="(top level)"
          options={parents.map((p) => ({ value: p.id, label: p.label }))}
        />
      </div>
      <fieldset className="flex flex-col gap-2">
        <legend className="text-sm font-medium">Attributes</legend>
        {rows.map((row, i) => (
          <div key={i} className="grid grid-cols-12 items-center gap-2">
            <Input
              aria-label="Key"
              placeholder="key (e.g. bore_mm)"
              className="col-span-3"
              value={row.key}
              onChange={(e) => update(i, { key: e.target.value })}
            />
            <Input
              aria-label="Label"
              placeholder="Label"
              className="col-span-3"
              value={row.label}
              onChange={(e) => update(i, { label: e.target.value })}
            />
            <Select
              aria-label="Type"
              className="col-span-2"
              value={row.type}
              onChange={(e) => update(i, { type: e.target.value as Row["type"] })}
            >
              <option value="text">Text</option>
              <option value="number">Number</option>
              <option value="boolean">Yes/no</option>
              <option value="enum">List</option>
            </Select>
            <Input
              aria-label="Options"
              placeholder="options, comma separated"
              className="col-span-2"
              disabled={row.type !== "enum"}
              value={row.options}
              onChange={(e) => update(i, { options: e.target.value })}
            />
            <label className="col-span-1 flex items-center gap-1 text-xs">
              <input
                type="checkbox"
                checked={row.required}
                onChange={(e) => update(i, { required: e.target.checked })}
              />
              Required
            </label>
            <Button
              variant="ghost"
              size="sm"
              className="col-span-1"
              onClick={() => setRows((prev) => prev.filter((_, j) => j !== i))}
            >
              Remove
            </Button>
          </div>
        ))}
        <FieldMessage name="attribute_schema" />
        <div>
          <Button variant="outline" size="sm" onClick={() => setRows((prev) => [...prev, EMPTY])}>
            Add attribute
          </Button>
        </div>
      </fieldset>
      <div>
        <SubmitButton>Create category</SubmitButton>
      </div>
    </ActionForm>
  );
}
