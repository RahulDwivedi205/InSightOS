import type { ReactNode } from "react";

export interface ShareItem {
  key: string;
  label: ReactNode;
  detail?: ReactNode;
  value: number;
  text: string;
}

/** Ranked bars on one scale. Negative values are drawn hatched. */
export function ShareBars({ items }: { items: ShareItem[] }) {
  const max = Math.max(...items.map((i) => Math.abs(i.value)), 1);
  return (
    <ol className="space-y-3.5">
      {items.map((item) => (
        <li key={item.key}>
          <div className="flex items-baseline justify-between gap-4 text-[15px]">
            <span className="min-w-0">
              <span className="font-semibold">{item.label}</span>
              {item.detail && <span className="ml-2 text-[13px] text-smoke">{item.detail}</span>}
            </span>
            <span className="font-semibold whitespace-nowrap tabular-nums">{item.text}</span>
          </div>
          <div className="mt-1.5 h-2.5 bg-ink/7" aria-hidden="true">
            <div
              className={`h-full rounded-r-[4px] ${item.value < 0 ? "hatch text-ink" : "bg-signal"}`}
              style={{ width: `${(Math.abs(item.value) / max) * 100}%` }}
            />
          </div>
        </li>
      ))}
    </ol>
  );
}
