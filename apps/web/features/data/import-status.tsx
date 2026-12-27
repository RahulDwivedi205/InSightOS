import { Tag } from "@/components/ui";
import type { ImportRecord } from "@/lib/api";

function tone(status: string) {
  if (status === "succeeded") return "good";
  if (status.startsWith("awaiting")) return "warn";
  if (status === "failed") return "bad";
  return "neutral";
}

export function ImportStatus({ status }: { status: string }) {
  return <Tag tone={tone(status)}>{status.replaceAll("_", " ")}</Tag>;
}

/** Demo imports skip the preview, so they only carry the committed count. */
export function importCount(imp: ImportRecord, kind: "orders" | "order_items"): number {
  return Number(imp.counts[kind] ?? imp.counts[`committed_${kind}`] ?? 0);
}
