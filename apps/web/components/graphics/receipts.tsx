import { DEMO_LINES } from "@/lib/demo-store";

/* Every figure here is the bundled mini_store demo, matching expected_metrics.json. */

function Line({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between gap-4">
      <span>{label}</span>
      <span>{value}</span>
    </div>
  );
}

export function OrderReceipt({ className = "" }: { className?: string }) {
  return (
    <div
      className={`receipt w-[290px] bg-white px-6 pt-6 font-mono text-[13px] leading-[1.75] font-medium text-ink ${className}`}
    >
      <div className="flex items-start justify-between">
        <span className="font-display text-[34px] leading-none font-black tracking-[-0.05em]">
          Mini
          <br />
          Store
        </span>
        <svg viewBox="0 0 24 24" className="h-8 w-8" aria-hidden="true">
          <path d="M2 3h11v4H2zM2 10h15v4H2zM2 17h20v4H2z" fill="currentColor" />
        </svg>
      </div>
      <div className="mt-4">01–02 Dec 2026, INR</div>
      <div className="rule-dash my-3" />
      {DEMO_LINES.map((o, i) => (
        <div key={i} className={o.canceled ? "line-through decoration-2" : undefined}>
          <Line label={o.item} value={o.amount} />
        </div>
      ))}
      <div className="rule-dash my-3" />
      <Line label="Gross" value="3,300.00" />
      <Line label="Discounts" value="−110.00" />
      <Line label="Refunds" value="−200.00" />
      <div className="rule-dash my-3" />
      <div className="flex items-end justify-between">
        <span className="text-[15px]">Net</span>
        <span className="figure text-[34px]">2,990.00</span>
      </div>
    </div>
  );
}
