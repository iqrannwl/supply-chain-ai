"use client";

import { Alert } from "@scai/ui";
import { useState } from "react";

import type { FormState } from "@/lib/catalog";

import { ActionForm, SubmitButton, useLastState } from "./action-form";
import { TextareaField, TextField } from "./fields";

export interface IdentifierFieldDef {
  key: string;
  label: string;
  required?: boolean;
  pattern?: string | null;
  countries?: string[];
  duplicate_check?: boolean;
}

export interface SupplierDefaults {
  id?: string;
  version?: number;
  code?: string;
  legal_name?: string;
  trading_name?: string | null;
  country?: string | null;
  default_currency?: string;
  identifiers?: Record<string, string>;
  payment_terms_text?: string | null;
  payment_terms_net_days?: number | null;
  incoterms?: string | null;
  notes?: string | null;
}

/** Shown after the API reports possible duplicates: the user may confirm with a reason. */
function DuplicateConfirmation() {
  const state = useLastState();
  if (state.code !== "POSSIBLE_DUPLICATE") return null;
  return (
    <div className="flex flex-col gap-3 rounded-md border border-amber-300 p-4 dark:border-amber-700">
      <Alert variant="warning">
        Similar suppliers already exist (see the highlighted fields). Check them first; create this
        supplier only if it is really a different company.
      </Alert>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" name="acknowledge_duplicates" />
        This is a different supplier — create it anyway
      </label>
      <TextField
        label="Reason (recorded in the audit log)"
        name="duplicate_reason"
        placeholder="e.g. separate legal entity of the same group"
      />
    </div>
  );
}

function IdentifierInput({
  def,
  value,
  onChange,
}: {
  def: IdentifierFieldDef;
  value: string;
  onChange: (value: string) => void;
}) {
  const where = def.countries?.length ? `Applies to ${def.countries.join(", ")}` : undefined;
  const hint = [where, def.required ? "required to submit" : undefined].filter(Boolean).join(" · ");
  return (
    <TextField
      label={def.label}
      name={`identifiers.${def.key}`}
      hint={hint || undefined}
      value={value}
      onChange={(e) => onChange(e.target.value)}
    />
  );
}

/** Create or edit a supplier. Identifier inputs come from the tenant's configuration. */
export function SupplierForm({
  action,
  identifierFields,
  defaults = {},
  idempotencyKey,
}: {
  action: (state: FormState, form: FormData) => Promise<FormState>;
  identifierFields: IdentifierFieldDef[];
  defaults?: SupplierDefaults;
  idempotencyKey?: string;
}) {
  const editing = Boolean(defaults.id);
  const [values, setValues] = useState<Record<string, string>>(defaults.identifiers ?? {});
  const hidden: Record<string, string | number> = {
    identifiers: JSON.stringify(
      Object.fromEntries(Object.entries(values).map(([k, v]) => [k, v.trim() || null])),
    ),
  };
  if (editing) {
    hidden.id = defaults.id ?? "";
    hidden.version = defaults.version ?? 0;
  }
  if (idempotencyKey) hidden.idempotency_key = idempotencyKey;

  return (
    <ActionForm action={action} fields={hidden} className="max-w-3xl">
      <div className="grid gap-4 sm:grid-cols-3">
        {editing ? null : (
          <TextField label="Code" name="code" required defaultValue={defaults.code} />
        )}
        <div className="sm:col-span-2">
          <TextField
            label="Legal name"
            name="legal_name"
            required
            defaultValue={defaults.legal_name}
          />
        </div>
        <TextField
          label="Trading name"
          name="trading_name"
          defaultValue={defaults.trading_name ?? ""}
        />
        <TextField
          label="Country (ISO code)"
          name="country"
          placeholder="US"
          maxLength={2}
          defaultValue={defaults.country ?? ""}
        />
        <TextField
          label="Default currency"
          name="default_currency"
          required
          placeholder="USD"
          maxLength={3}
          defaultValue={defaults.default_currency ?? ""}
        />
      </div>
      {identifierFields.length ? (
        <fieldset className="grid gap-4 sm:grid-cols-3">
          <legend className="mb-2 text-sm font-medium">Identifiers</legend>
          {identifierFields.map((def) => (
            <IdentifierInput
              key={def.key}
              def={def}
              value={values[def.key] ?? ""}
              onChange={(v) => setValues((prev) => ({ ...prev, [def.key]: v }))}
            />
          ))}
        </fieldset>
      ) : null}
      <div className="grid gap-4 sm:grid-cols-3">
        <TextField
          label="Payment terms"
          name="payment_terms_text"
          placeholder="Net 30"
          defaultValue={defaults.payment_terms_text ?? ""}
        />
        <TextField
          label="Net days"
          name="payment_terms_net_days"
          inputMode="numeric"
          defaultValue={defaults.payment_terms_net_days?.toString() ?? ""}
        />
        <TextField label="Incoterms" name="incoterms" defaultValue={defaults.incoterms ?? ""} />
      </div>
      <TextareaField label="Notes (internal)" name="notes" defaultValue={defaults.notes ?? ""} />
      {editing ? null : <DuplicateConfirmation />}
      <div>
        <SubmitButton>{editing ? "Save changes" : "Create supplier"}</SubmitButton>
      </div>
    </ActionForm>
  );
}
