import type { ListingStatus } from "@/lib/api";
import { STATUS_LABELS } from "@/lib/format";
import { Tag, type Tone } from "@/components/ui";

const STATUS_TONES: Record<ListingStatus, Tone> = { ACTIVE: "good", STALE: "warn", REMOVED: "info", SOLD: "info" };

export function StatusBadge({ status }: { status: ListingStatus }) {
  return <Tag tone={STATUS_TONES[status]}>{STATUS_LABELS[status]}</Tag>;
}
