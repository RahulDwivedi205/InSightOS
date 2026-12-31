"use client";

import { useRef, type KeyboardEvent } from "react";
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

/** Every alert on one trace: spikes go up, drops go down, taller means further from normal.
    With `onSelect` each mark is a button; the trace is one tab stop and the arrow keys (plus
    Home and End) move between marks in date order. */
export function Seismograph({
  tremors,
  onSelect,
  selected = null,
}: {
  tremors: Tremor[];
  onSelect?: (id: string) => void;
  selected?: string | null;
}) {
  const marks = useRef<Array<HTMLButtonElement | null>>([]);
  if (tremors.length === 0) return null;
  const times = tremors.map((t) => time(t.date));
  const first = Math.min(...times);
  const span = Math.max(...times) - first;
  const max = Math.max(...tremors.map((t) => t.score));
  const at = (iso: string) => (span === 0 ? 50 : 4 + ((time(iso) - first) / span) * 86);

  // Sales and units often jump together; set them side by side so both can be reached.
  const sameDayBefore = (i: number) =>
    tremors.slice(0, i).filter((t) => t.date === tremors[i].date).length;

  // Keyboard order follows the dates, whatever order the tremors arrive in.
  const order = tremors.map((_, i) => i).sort((a, b) => times[a] - times[b] || a - b);
  const focusIndex = Math.max(0, tremors.findIndex((t) => t.id === selected));

  function onKey(e: KeyboardEvent<HTMLButtonElement>, i: number) {
    const pos = order.indexOf(i);
    const next =
      e.key === "ArrowRight" || e.key === "ArrowDown" ? order[Math.min(order.length - 1, pos + 1)]
      : e.key === "ArrowLeft" || e.key === "ArrowUp" ? order[Math.max(0, pos - 1)]
      : e.key === "Home" ? order[0]
      : e.key === "End" ? order[order.length - 1]
      : null;
    if (next === null) return;
    e.preventDefault();
    marks.current[next]?.focus();
    onSelect?.(tremors[next].id);
  }

  return (
    <div>
      <div className="relative h-[190px]" role={onSelect ? "toolbar" : undefined} aria-label={onSelect ? "Alerts by date" : undefined}>
        <div className="absolute inset-x-0 top-1/2 border-t-2 border-ink" />
        <span className="absolute top-0 left-0 text-[12px]">Spikes</span>
        <span className="absolute bottom-0 left-0 text-[12px]">Drops</span>
        {tremors.map((t, i) => {
          const isSelected = selected === t.id;
          return (
            <button
              key={t.id}
              ref={(el) => {
                marks.current[i] = el;
              }}
              type="button"
              aria-label={t.label}
              aria-pressed={onSelect ? isSelected : undefined}
              title={t.label}
              tabIndex={onSelect ? (i === focusIndex ? 0 : -1) : undefined}
              onClick={() => onSelect?.(t.id)}
              onKeyDown={onSelect ? (e) => onKey(e, i) : undefined}
              className={`group absolute flex w-3.5 -translate-x-1/2 justify-center ${
                t.up ? "bottom-1/2 items-end" : "top-1/2 items-start"
              }`}
              style={{ left: `calc(${at(t.date)}% + ${sameDayBefore(i) * 14}px)`, height: `${12 + (t.score / max) * 36}%` }}
            >
              <span
                className={`h-full transition-[width] group-hover:w-[11px] ${isSelected ? "w-[11px]" : "w-[5px]"} ${
                  t.up ? "anim-grow rounded-t-[3px]" : "rounded-b-[3px]"
                } ${t.open ? "bg-signal" : "bg-ink/35"}`}
              />
            </button>
          );
        })}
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
