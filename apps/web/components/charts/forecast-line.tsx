"use client";

import { useState } from "react";
import { shortDate } from "@/lib/format";
import { DateAxis, Gridlines, niceMax, Tooltip } from "./frame";

export interface ForecastDatum {
  date: string;
  value: number;
  lower: number | null;
  upper: number | null;
}

/** Point estimate as a line, with the 80% interval as a band when it exists. */
export function ForecastLine({ data }: { data: ForecastDatum[] }) {
  const [hover, setHover] = useState<number | null>(null);
  const n = data.length;
  const top = niceMax(Math.max(...data.map((d) => Math.max(d.value, d.upper ?? 0))));
  const x = (i: number) => ((i + 0.5) / n) * 100;
  const y = (v: number) => 100 - (v / top) * 100;
  const hasBand = data.every((d) => d.lower !== null && d.upper !== null);
  const path = (pick: (d: ForecastDatum) => number) => data.map((d, i) => `${x(i)},${y(pick(d))}`);
  const active = hover !== null ? data[hover] : undefined;

  return (
    <div>
      {hasBand && (
        <div className="mb-8 flex gap-5 text-[13px]">
          <span className="flex items-center gap-2">
            <span className="h-0.5 w-5 bg-ink" /> Point estimate
          </span>
          <span className="flex items-center gap-2">
            <span className="h-3.5 w-5 bg-canary outline outline-ink/25" /> 80% interval
          </span>
        </div>
      )}
      <div className="relative ml-14 h-[280px]" onMouseLeave={() => setHover(null)}>
        <Gridlines top={top} />
        <svg
          viewBox="0 0 100 100"
          preserveAspectRatio="none"
          className="anim-draw absolute inset-0 h-full w-full overflow-visible"
          role="img"
          aria-label={`Forecast units per day for ${n} days.`}
        >
          {hasBand && (
            <polygon
              points={[...path((d) => d.upper!), ...path((d) => d.lower!).reverse()].join(" ")}
              fill="var(--color-canary)"
              stroke="rgb(18 19 22 / 0.25)"
              vectorEffect="non-scaling-stroke"
            />
          )}
          <polyline
            points={path((d) => d.value).join(" ")}
            fill="none"
            stroke="var(--color-ink)"
            strokeWidth="2.5"
            strokeLinejoin="round"
            vectorEffect="non-scaling-stroke"
          />
        </svg>
        {active && hover !== null && (
          <>
            <div
              className="pointer-events-none absolute inset-y-0 border-l border-ink/40"
              style={{ left: `${x(hover)}%` }}
            />
            <div
              className="pointer-events-none absolute h-3 w-3 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white bg-signal"
              style={{ left: `${x(hover)}%`, top: `${y(active.value)}%` }}
            />
            <Tooltip at={(hover + 0.5) / n}>
              <div className="font-semibold">{active.value} units</div>
              <div className="text-smoke-2">
                {shortDate(active.date)}
                {active.lower !== null && `, ${active.lower} to ${active.upper}`}
              </div>
            </Tooltip>
          </>
        )}
        <div className="absolute inset-0 flex">
          {data.map((d, i) => (
            <div key={d.date} className="flex-1" onMouseEnter={() => setHover(i)} />
          ))}
        </div>
      </div>
      <DateAxis dates={data.map((d) => d.date)} />
    </div>
  );
}
