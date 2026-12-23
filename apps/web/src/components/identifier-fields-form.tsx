"use client";

import { Button, Input } from "@scai/ui";
import { useState } from "react";

import type { FormState } from "@/lib/catalog";

import { ActionForm, SubmitButton } from "./action-form";
import { FieldMessage } from "./fields";
import type { IdentifierFieldDef } from "./supplier-form";

interface Row {
  key: string;
  label: string;
  required: boolean;
  pattern: string;
  countries: string;
  duplicate_check: boolean;
}

const EMPTY: Row = {
  key: "",
  label: "",
  required: false,
  pattern: "",
  countries: "",
  duplicate_check: false,
};

function toRow(f: IdentifierFieldDef): Row {
  return {
    key: f.key,
    label: f.label,
    required: Boolean(f.required),
    pattern: f.pattern ?? "",
    countries: (f.countries ?? []).join(", "),
    duplicate_check: Boolean(f.duplicate_check),
  };
}

/** Edit the tenant's supplier identifier fields (tax and registration numbers). */
export function IdentifierFieldsForm({
  action,
  fields,
  version,
}: {
  action: (state: FormState, form: FormData) => Promise<FormState>;
  fields: IdentifierFieldDef[];
  version: number;
}) {
  const [rows, setRows] = useState<Row[]>(fields.map(toRow));
  const payload = rows
    .filter((r) => r.key)
    .map((r) => ({
      key: r.key.trim(),
      label: r.label.trim() || r.key.trim(),
      required: r.required,
      pattern: r.pattern.trim() || null,
      countries: r.countries
        .split(",")
        .map((c) => c.trim().toUpperCase())
        .filter(Boolean),
      duplicate_check: r.duplicate_check,
    }));
  const update = (i: number, patch: Partial<Row>) =>
    setRows((prev) => prev.map((r, j) => (j === i ? { ...r, ...patch } : r)));

  return (
    <ActionForm action={action} fields={{ fields: JSON.stringify(payload), version }}>
      <div className="grid grid-cols-12 gap-2 text-xs font-medium text-zinc-500">
        <span className="col-span-2">Key</span>
        <span className="col-span-3">Label</span>
        <span className="col-span-2">Format (regular expression)</span>
        <span className="col-span-2">Countries</span>
        <span className="col-span-3" />
      </div>
      {rows.map((row, i) => (
        <div key={i} className="grid grid-cols-12 items-center gap-2">
          <Input
            aria-label="Key"
            placeholder="vat"
            className="col-span-2"
            value={row.key}
            onChange={(e) => update(i, { key: e.target.value })}
          />
          <Input
            aria-label="Label"
            placeholder="VAT number"
            className="col-span-3"
            value={row.label}
            onChange={(e) => update(i, { label: e.target.value })}
          />
          <Input
            aria-label="Format"
            placeholder="optional"
            className="col-span-2 font-mono"
            value={row.pattern}
            onChange={(e) => update(i, { pattern: e.target.value })}
          />
          <Input
            aria-label="Countries"
            placeholder="all, or GB, DE"
            className="col-span-2"
            value={row.countries}
            onChange={(e) => update(i, { countries: e.target.value })}
          />
          <label className="col-span-1 flex items-center gap-1 text-xs">
            <input
              type="checkbox"
              checked={row.required}
              onChange={(e) => update(i, { required: e.target.checked })}
            />
            Required
          </label>
          <label className="col-span-1 flex items-center gap-1 text-xs">
            <input
              type="checkbox"
              checked={row.duplicate_check}
              onChange={(e) => update(i, { duplicate_check: e.target.checked })}
            />
            Dup. check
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
      <FieldMessage name="fields" />
      <div className="flex gap-2">
        <Button variant="outline" size="sm" onClick={() => setRows((prev) => [...prev, EMPTY])}>
          Add field
        </Button>
        <SubmitButton size="sm">Save fields</SubmitButton>
      </div>
    </ActionForm>
  );
}
