import { Plus } from "lucide-react";
import { ShareBars, type ShareItem } from "@/components/charts";
import { formatAmount } from "@/lib/format";
import type { Evidence } from "./use-analyst";

type Row = Record<string, unknown>;
const rows = (value: unknown): Row[] => (Array.isArray(value) ? (value as Row[]) : []);

/** Turns the evidence we know how to draw into bars; everything stays readable as raw JSON. */
function toBars(ev: Evidence): ShareItem[] {
  const contributors = rows(ev.top_contributors);
  const source = contributors.length ? contributors : ev.tool === "rank_products" ? rows(ev.items) : [];
  const field = contributors.length ? "delta_minor" : "net_sales_minor";
  return source
    .filter((r) => typeof r[field] === "number" && typeof r.sku === "string")
    .map((r) => {
      const value = r[field] as number;
      return {
        key: r.sku as string,
        label: String(r.name ?? r.sku),
        detail: String(r.sku),
        value,
        text: `${contributors.length && value > 0 ? "+" : ""}${formatAmount(value)}`,
      };
    });
}

export function EvidenceCard({ evidence }: { evidence: Evidence }) {
  const bars = toBars(evidence);
  return (
    <div className="border-t border-dashed border-ink/40 pt-4">
      {bars.length > 0 && (
        <div className="mb-4">
          <ShareBars items={bars} />
        </div>
      )}
      <details className="group">
        <summary className="flex list-none flex-wrap items-center gap-x-3 gap-y-1 text-[14px] [&::-webkit-details-marker]:hidden">
          <Plus className="h-4 w-4 transition-transform group-open:rotate-45" aria-hidden="true" />
          <span className="font-semibold">Evidence</span>
          <span className="font-mono">{evidence.tool}</span>
          {evidence.query_id && (
            <span className="font-mono text-[13px] text-smoke">{evidence.query_id}</span>
          )}
        </summary>
        <pre className="mt-3 overflow-x-auto bg-paper p-4 font-mono text-[13px] leading-relaxed">
          {JSON.stringify(evidence, null, 2)}
        </pre>
      </details>
    </div>
  );
}
