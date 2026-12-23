"use client";

import { Field, Input, Select, Textarea } from "@scai/ui";
import type { ComponentProps } from "react";

import { useFieldError } from "./action-form";

/** A labelled input whose error comes from the API's field errors. */
export function TextField({
  label,
  name,
  hint,
  ...props
}: ComponentProps<"input"> & { label: string; name: string; hint?: string }) {
  const error = useFieldError(name);
  return (
    <Field label={label} htmlFor={name} error={error} hint={hint}>
      <Input
        id={name}
        name={name}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? `${name}-error` : undefined}
        {...props}
      />
    </Field>
  );
}

export function SelectField({
  label,
  name,
  options,
  placeholder,
  ...props
}: ComponentProps<"select"> & {
  label: string;
  name: string;
  options: { value: string; label: string }[];
  placeholder?: string;
}) {
  const error = useFieldError(name);
  return (
    <Field label={label} htmlFor={name} error={error}>
      <Select
        id={name}
        name={name}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? `${name}-error` : undefined}
        {...props}
      >
        {placeholder !== undefined ? <option value="">{placeholder}</option> : null}
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </Select>
    </Field>
  );
}

export function TextareaField({
  label,
  name,
  ...props
}: ComponentProps<"textarea"> & { label: string; name: string }) {
  const error = useFieldError(name);
  return (
    <Field label={label} htmlFor={name} error={error}>
      <Textarea id={name} name={name} aria-invalid={error ? true : undefined} {...props} />
    </Field>
  );
}

/** The API's message for a field that has no single input (for example a JSON list). */
export function FieldMessage({ name }: { name: string }) {
  const error = useFieldError(name);
  return error ? (
    <p role="alert" className="text-xs text-red-600">
      {error}
    </p>
  ) : null;
}
