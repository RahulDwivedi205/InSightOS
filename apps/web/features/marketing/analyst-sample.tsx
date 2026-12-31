"use client";

import { formatAmount, plural } from "@/lib/format";
import { useBench } from "./bench";

/** The AI analyst's sample answer, worked out from the same switches as the order bench
    above, so changing an order there changes the answer here. */
export function AnalystSample() {
  const { totals, pristine } = useBench();
  return (
    <div className="receipt bg-white px-7 pt-7 text-ink">
      <p className="font-mono text-[14px]">What were net sales?</p>
      <p className="mt-4 text-[20px] leading-snug font-semibold" aria-live="polite">
        Net item sales were INR {formatAmount(totals.net)}, across {plural(totals.orders, "eligible order")} and{" "}
        {plural(totals.units, "unit")}.
      </p>
      <p className="mt-6 border-t border-dashed border-ink/40 pt-4 font-mono text-[13px]">
        Evidence: get_kpis, demo store{pristine ? " as loaded" : " with your changes above"}
      </p>
    </div>
  );
}
