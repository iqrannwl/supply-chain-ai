"use client";

import { Alert, Button, type ButtonProps, cn } from "@scai/ui";
import {
  createContext,
  startTransition,
  useActionState,
  useContext,
  useEffect,
  useRef,
} from "react";
import { useFormStatus } from "react-dom";

import type { FormState } from "@/lib/catalog";

type Action = (state: FormState, form: FormData) => Promise<FormState>;

const FieldErrors = createContext<Record<string, string>>({});
const LastState = createContext<FormState>({});

/** The last result of the surrounding ActionForm (for example to react to an error code). */
export function useLastState(): FormState {
  return useContext(LastState);
}
const Pending = createContext(false);

/** Field-level messages from the last submission, keyed by API field name. */
export function useFieldError(name: string): string | undefined {
  return useContext(FieldErrors)[name];
}

/** A form bound to a server action, with the API's message shown above the fields. */
export function ActionForm({
  action,
  fields = {},
  children,
  className,
  successMessage = true,
}: {
  action: Action;
  fields?: Record<string, string | number>;
  children: React.ReactNode;
  className?: string;
  successMessage?: boolean;
}) {
  const [state, formAction, pending] = useActionState(action, {});
  const formRef = useRef<HTMLFormElement>(null);
  // Clear the fields only after a successful change; after an error the user keeps their input.
  useEffect(() => {
    if (state.ok) formRef.current?.reset();
  }, [state]);
  return (
    <form
      ref={formRef}
      className={cn("flex flex-col gap-4", className)}
      noValidate
      aria-busy={pending}
      onSubmit={(event) => {
        // Submitting through onSubmit (not the action prop) stops React resetting the form.
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        startTransition(() => formAction(data));
      }}
    >
      {Object.entries(fields).map(([name, value]) => (
        <input key={name} type="hidden" name={name} value={String(value)} />
      ))}
      {state.message && (!state.ok || successMessage) ? (
        <Alert variant={state.ok ? "success" : "destructive"}>{state.message}</Alert>
      ) : null}
      <Pending.Provider value={pending}>
        <LastState.Provider value={state}>
          <FieldErrors.Provider value={state.fields ?? {}}>{children}</FieldErrors.Provider>
        </LastState.Provider>
      </Pending.Provider>
    </form>
  );
}

export function SubmitButton({ children, ...props }: ButtonProps) {
  // ActionForm submits through a transition, ActionButton through the form action.
  const inTransition = useContext(Pending);
  const status = useFormStatus();
  const pending = inTransition || status.pending;
  return (
    <Button type="submit" disabled={pending} aria-busy={pending} {...props}>
      {pending ? "Saving…" : children}
    </Button>
  );
}

/** One button that runs an action, with any error shown next to it. */
export function ActionButton({
  action,
  fields,
  children,
  confirm,
  ...props
}: ButtonProps & {
  action: Action;
  fields: Record<string, string | number>;
  confirm?: string;
}) {
  const [state, formAction] = useActionState(action, {});
  return (
    <form
      action={formAction}
      className="inline-flex flex-col items-start gap-1"
      onSubmit={(event) => {
        if (confirm && !window.confirm(confirm)) event.preventDefault();
      }}
    >
      {Object.entries(fields).map(([name, value]) => (
        <input key={name} type="hidden" name={name} value={String(value)} />
      ))}
      <SubmitButton {...props}>{children}</SubmitButton>
      {state.message && !state.ok ? (
        <span role="alert" className="max-w-xs text-xs text-red-600">
          {state.message}
        </span>
      ) : null}
    </form>
  );
}
