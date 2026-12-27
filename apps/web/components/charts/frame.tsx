import type { ReactNode } from "react";
import { formatCompact, shortDate } from "@/lib/format";

/** Round a maximum up to a clean axis top whose midpoint is also a clean number. */
export function niceMax(max: number): number {
  if (max <= 0) return 1;
  const pow = 10 ** Math.floor(Math.log10(max));
  const step = [1, 1.2, 1.6, 2, 3, 4, 5, 6, 8, 10].find((s) => s * pow >= max) ?? 10;
  return step * pow;
}

export function Gridlines({ top }: { top: number }) {
  return (
    <>
      {[1, 0.5, 0].map((f) => (
        <div
          key={f}
          className={`absolute right-0 left-0 border-t ${f === 0 ? "border-ink" : "border-ink/12"}`}
          style={{ bottom: `${f * 100}%` }}
        >
          <span className="absolute -top-2.5 right-full mr-3 text-[12px] text-smoke tabular-nums">
            {formatCompact(top * f)}
          </span>
        </div>
      ))}
    </>
  );
}

export function Tooltip({ at, children }: { at: number; children: ReactNode }) {
  const shift = at < 0.2 ? "0%" : at > 0.8 ? "-100%" : "-50%";
  return (
    <div
      className="pointer-events-none absolute -top-2 z-10 rounded-control bg-ink px-3.5 py-2.5 text-[13px] leading-snug whitespace-nowrap text-white"
      style={{ left: `${at * 100}%`, transform: `translate(${shift}, -60%)` }}
    >
      {children}
    </div>
  );
}

export function DateAxis({ dates }: { dates: string[] }) {
  const n = dates.length;
  const every = Math.max(1, Math.ceil(n / 6));
  return (
    <div className="relative mt-2.5 ml-14 h-5 text-[12px] text-smoke">
      {dates.map((d, i) =>
        i % every === 0 ? (
          <span
            key={d}
            className="absolute -translate-x-1/2 whitespace-nowrap"
            style={{ left: `${((i + 0.5) / n) * 100}%` }}
          >
            {shortDate(d)}
          </span>
        ) : null
      )}
    </div>
  );
}
