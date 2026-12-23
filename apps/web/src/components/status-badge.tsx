import { Badge } from "@scai/ui";

const VARIANTS: Record<string, "success" | "warning" | "muted"> = {
  active: "success",
  approved: "success",
  inactive: "warning",
  draft: "warning",
  pending_approval: "warning",
  rejected: "warning",
  suspended: "warning",
};

export function StatusBadge({ status }: { status: string }) {
  return <Badge variant={VARIANTS[status] ?? "muted"}>{status.replace("_", " ")}</Badge>;
}
