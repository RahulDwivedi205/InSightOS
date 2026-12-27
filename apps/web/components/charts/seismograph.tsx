"use client";

import { shortDate } from "@/lib/format";

export interface Tremor {
  id: string;
  date: string;
  score: number;
  up: boolean;
  open: boolean;
  label: string;
}

const time = (iso: string) => Date.parse(`${iso}T00:00:00Z`);

/** Every alert on one trace: spikes go up, drops go down, taller means further from normal. */
export function Seismograph({
  tremors,
  onSelect,
}: {
  tremors: Tremor[];
  onSelect?: (id: string) => void;
}) {
  const times = tremors.map((t) => time(t.date));
  const first = Math.min(...times);
  const span = Math.max(...times) - first;
  const max = Math.max(...tremors.map((t) => t.score));
  const at = (iso: string) => (span === 0 ? 50 : 4 + ((time(iso) - first) / span) * 86);

  // Sales and units often jump together; set them side by side so both can be reached.
  const sameDayBefore = (i: number) =>
    tremors.slice(0, i).filter((t) => t.date === tremors[i].date).length;

  return (
    <div>
      <div className="relative h-[190px]">
        <div className="absolute inset-x-0 top-1/2 border-t-2 border-ink" />
        <span className="absolute top-0 left-0 text-[12px]">Spikes</span>
        <span className="absolute bottom-0 left-0 text-[12px]">Drops</span>
        {tremors.map((t, i) => (
          <button
            key={t.id}
            type="button"
            aria-label={t.label}
            title={t.label}
            onClick={() => onSelect?.(t.id)}
            className={`group absolute flex w-3.5 -translate-x-1/2 justify-center ${
              t.up ? "bottom-1/2 items-end" : "top-1/2 items-start"
            }`}
            style={{ left: `calc(${at(t.date)}% + ${sameDayBefore(i) * 14}px)`, height: `${12 + (t.score / max) * 36}%` }}
          >
            <span
              className={`h-full w-[5px] transition-[width] group-hover:w-[11px] ${
                t.up ? "anim-grow rounded-t-[3px]" : "rounded-b-[3px]"
              } ${t.open ? "bg-signal" : "bg-ink/35"}`}
            />
          </button>
        ))}
      </div>
      <div className="mt-3 flex flex-wrap justify-between gap-x-6 gap-y-1 text-[13px]">
        <span>
          {shortDate(tremors.reduce((a, b) => (a.date < b.date ? a : b)).date)}
          {span > 0 && ` to ${shortDate(tremors.reduce((a, b) => (a.date > b.date ? a : b)).date)}`}
        </span>
        <span className="flex gap-5">
          <span className="flex items-center gap-2">
            <span className="h-3 w-[5px] bg-signal" /> Open
          </span>
          <span className="flex items-center gap-2">
            <span className="h-3 w-[5px] bg-ink/35" /> Handled
          </span>
        </span>
      </div>
    </div>
  );
}
