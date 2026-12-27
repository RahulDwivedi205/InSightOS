"use client";

import { useState } from "react";
import { IsoBox, IsoScene, project } from "@/components/graphics/iso";
import { shortDate, WEEKDAYS, weekdayIndex } from "@/lib/format";

export interface RhythmDay {
  date: string;
  value: number;
  label: string;
}

const MAX_WEEKS = 8;
const CELL = 30;

/** One hue, light to dark, stretched over the values on show. */
const heat = (share: number, lowest: number) => {
  const at = lowest < 1 ? (share - lowest) / (1 - lowest) : 1;
  return `color-mix(in oklab, #fff, var(--color-signal) ${Math.round(Math.max(0, at) * 100)}%)`;
};

/** Up to eight recent weeks as a block of days: the weekly habit shows up as a ridge. */
export function Rhythm({ days }: { days: RhythmDay[] }) {
  const [active, setActive] = useState<RhythmDay | null>(null);
  const weeks: RhythmDay[][] = [];
  days.forEach((d, i) => {
    if (i === 0 || weekdayIndex(d.date) === 0) weeks.push([]);
    weeks.at(-1)!.push(d);
  });
  const shown = weeks.slice(-MAX_WEEKS);
  const max = Math.max(...shown.flat().map((d) => d.value), 1);
  const low = Math.min(...shown.flat().map((d) => d.value));
  const depth = shown.length * CELL;
  const left = project([0, depth, 0])[0] - 34;
  const right = project([7 * CELL, 0, 0])[0] + 26;
  const bottom = project([7 * CELL, depth, 0])[1] + 26;

  return (
    <div onMouseLeave={() => setActive(null)}>
      <IsoScene
        viewBox={`${left} -100 ${right - left} ${bottom + 100}`}
        className="max-h-[360px] w-full"
        label="Daily net sales by weekday and week. Every value is in the daily figures table."
      >
        {shown.map((week, w) =>
          week.map((d) => {
            const share = Math.max(0, d.value / max);
            const height = 2 + share * 70;
            const on = active?.date === d.date;
            return (
              <g key={d.date} onMouseEnter={() => setActive(d)}>
                <IsoBox
                  at={[weekdayIndex(d.date) * CELL + 5, w * CELL + 5, 0]}
                  size={[CELL - 10, CELL - 10, height]}
                  fill={on ? "var(--color-ink)" : heat(share, low / max)}
                  strokeWidth={1.1}
                />
              </g>
            );
          })
        )}
        {WEEKDAYS.map((name, i) => {
          const [x, y] = project([i * CELL + CELL / 2, depth + 12, 0]);
          return (
            <text key={name} x={x} y={y + 8} textAnchor="middle" fontSize="10.5" fill="var(--color-ink)">
              {name}
            </text>
          );
        })}
      </IsoScene>
      <p className="mt-3 min-h-6 text-[15px]">
        {active ? (
          <>
            <strong>{active.label}</strong> on {WEEKDAYS[weekdayIndex(active.date)]} {shortDate(active.date)}
          </>
        ) : (
          <span className="opacity-75">
            {shown.length === 1 ? "One week" : `${shown.length} weeks`}, newest in front, stronger days taller and redder. Point at a day to read it.
          </span>
        )}
      </p>
    </div>
  );
}
