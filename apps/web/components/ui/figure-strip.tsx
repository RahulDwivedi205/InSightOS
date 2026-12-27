import type { ReactNode } from "react";

/** Figures separated by rules, for secondary numbers that do not need a card each. */
export function FigureStrip({
  items,
}: {
  items: Array<{ label: string; value: ReactNode; tone?: "bad" }>;
}) {
  return (
    <dl className="grid grid-cols-2 gap-x-6 gap-y-5 sm:grid-flow-col sm:auto-cols-fr sm:grid-cols-none">
      {items.map((item) => (
        <div key={item.label} className="border-l-2 border-line pl-4">
          <dt className="text-[13px] font-medium text-smoke">{item.label}</dt>
          <dd
            className={`figure mt-1.5 text-[24px] ${item.tone === "bad" ? "text-crimson" : ""}`}
          >
            {item.value}
          </dd>
        </div>
      ))}
    </dl>
  );
}
