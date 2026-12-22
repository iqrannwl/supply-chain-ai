/** RFC 9457 problem response returned by every SupplyChain AI API (API standards §5.2). */
export interface FieldError {
  field: string;
  code: string;
  message: string;
}

export interface Problem {
  type: string;
  title: string;
  status: number;
  code: string;
  detail?: string;
  errors?: FieldError[];
  correlation_id: string;
  retryable: boolean;
}

export function isProblem(value: unknown): value is Problem {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  return (
    typeof v.code === "string" &&
    typeof v.status === "number" &&
    typeof v.correlation_id === "string"
  );
}
