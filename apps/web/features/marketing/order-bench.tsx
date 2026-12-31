"use client";

import { Waterfall } from "@/components/charts";
import { CountUp } from "@/components/ui";
import { formatAmount } from "@/lib/format";
import { BENCH_ORDERS, useBench } from "./bench";

/** The demo store with its switches exposed. Uses the same rules as the API's daily metrics. */
export function OrderBench() {
  const { canceled, refunded, toggleCanceled, toggleRefunded, reset, pristine, totals } = useBench();
  const { gross, discounts, refunds, net } = totals;

  return (
    <section className="bg-white">
      <div className="mx-auto grid max-w-[1440px] gap-x-16 gap-y-14 px-5 py-24 sm:px-8 lg:grid-cols-[1.25fr_1fr] lg:py-36">
        <div>
          <h2 className="headline max-w-[11ch] text-[clamp(44px,6.6vw,104px)]">Cancel one. Watch it count.</h2>
          <p className="mt-6 max-w-[48ch] text-[18px] leading-relaxed text-smoke">
            This is the demo store. Switch an order off or take back its refund, and the sum beside
            it follows the same rules as your dashboard.
          </p>
          <ul className="mt-10">
            {BENCH_ORDERS.map(({ order, lines: items, refund }) => {
              const off = canceled.has(order);
              return (
                <li key={order} className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3 border-t-2 border-ink py-4">
                  <div className={`font-mono text-[15px] leading-relaxed transition-opacity ${off ? "line-through decoration-2 opacity-45" : ""}`}>
                    {items.map((l) => (
                      <div key={l.item} className="flex gap-5">
                        <span className="w-[17ch]">{l.item}</span>
                        <span className="tabular-nums">{l.amount}</span>
                      </div>
                    ))}
                  </div>
                  <div className="flex gap-2">
                    {refund > 0 && (
                      <button
                        type="button"
                        disabled={off}
                        aria-pressed={refunded.has(order)}
                        onClick={() => toggleRefunded(order)}
                        className={`btn btn-sm ${refunded.has(order) ? "bg-canary" : "btn-line"}`}
                      >
                        {refunded.has(order) ? `Refunded ${formatAmount(refund)}` : "Refund"}
                      </button>
                    )}
                    <button
                      type="button"
                      aria-pressed={off}
                      onClick={() => toggleCanceled(order)}
                      className={`btn btn-sm min-w-[104px] ${off ? "bg-pink" : "btn-line"}`}
                    >
                      {off ? "Cancelled" : "Cancel"}
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
          <button type="button" onClick={reset} disabled={pristine} className="btn btn-sm btn-line mt-2">
            Reset the demo store
          </button>
        </div>
        <div className="self-end lg:-rotate-2">
          <div className="receipt bg-canary px-7 pt-8 sm:px-10 sm:pt-10">
            <p className="font-mono text-[14px]">Net item sales, INR</p>
            <p className="figure mt-3 mb-9 text-[clamp(60px,6.6vw,104px)] tracking-[-0.06em]" aria-live="polite">
              <CountUp value={net} format={formatAmount} />
            </p>
            <Waterfall
              steps={[
                { key: "gross", kind: "total", label: "Gross item sales", value: gross, text: formatAmount(gross) },
                { key: "discounts", kind: "minus", label: "Discounts", value: discounts, text: formatAmount(discounts) },
                { key: "refunds", kind: "minus", label: "Refunds", value: refunds, text: formatAmount(refunds) },
                { key: "net", kind: "total", strong: true, label: "Net", value: net, text: formatAmount(net) },
              ]}
            />
          </div>
        </div>
      </div>
    </section>
  );
}
