import { Badge } from "@scai/ui";

export function StatusBadge({ status }: { status: string }) {
  const variant = status === "active" ? "success" : status === "inactive" ? "warning" : "muted";
  return <Badge variant={variant}>{status}</Badge>;
}
