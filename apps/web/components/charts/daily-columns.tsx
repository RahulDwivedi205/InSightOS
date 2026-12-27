"use client";

import { shortDate } from "@/lib/format";
import { DateAxis, Gridlines, niceMax, Tooltip } from "./frame";

export interface Column {
  date: string;
  value: number;
  label: string;
  detail: string;
}

/** One column per day, in major currency units. The hovered day is shared with the table. */
export function DailyColumns({
  data,
  active,
  onActive,
}: {
  data: Column[];
  active: string | null;
  onActive: (date: string | null) => void;
}) {
  const top = niceMax(Math.max(...data.map((d) => d.value)));
  const index = data.findIndex((d) => d.date === active);
  const current = data[index];
  return (
    <div>
      <div className="relative ml-14 h-[280px]" onMouseLeave={() => onActive(null)}>
        <Gridlines top={top} />
        <div className="absolute inset-0 flex">
          {data.map((d, i) => (
            <button
              key={d.date}
              type="button"
              aria-label={`${d.date}: ${d.label}, ${d.detail}`}
              onMouseEnter={() => onActive(d.date)}
              onFocus={() => onActive(d.date)}
              onBlur={() => onActive(null)}
              className="flex h-full min-w-0 flex-1 cursor-default items-end justify-center px-px focus-visible:outline-offset-0"
            >
              <span
                className={`anim-grow block w-full max-w-14 rounded-t-[4px] transition-colors ${
                  !current || d.date === active ? "bg-signal" : "bg-[#f3b3a2]"
                }`}
                style={{
                  height: `${Math.max(0, d.value / top) * 100}%`,
                  animationDelay: `${Math.min(i * 12, 400)}ms`,
                }}
              />
            </button>
          ))}
        </div>
        {current && (
          <Tooltip at={(index + 0.5) / data.length}>
            <div className="font-semibold">{current.label}</div>
            <div className="text-smoke-2">
              {shortDate(current.date)}, {current.detail}
            </div>
          </Tooltip>
        )}
      </div>
      <DateAxis dates={data.map((d) => d.date)} />
    </div>
  );
}
