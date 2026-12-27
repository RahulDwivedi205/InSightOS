import type { ForecastDatum, Tremor } from "@/components/charts";
import { addDays } from "@/lib/format";

/* Invented figures for the landing page's live charts. The page labels them as samples. */

const UNITS = [42, 38, 45, 51, 74, 88, 63, 44, 40, 47, 54, 78, 93, 66];

export const SAMPLE_FORECAST: ForecastDatum[] = UNITS.map((value, i) => ({
  date: addDays("2026-12-07", i),
  value,
  lower: Math.round(value * 0.82),
  upper: Math.round(value * 1.2),
}));

const EVENTS: Array<[string, number, boolean, boolean]> = [
  ["2026-10-09", 3.4, false, false],
  ["2026-10-24", 4.1, true, false],
  ["2026-11-08", 3.2, false, false],
  ["2026-11-27", 9.6, true, true],
  ["2026-11-30", 5.3, true, false],
  ["2026-12-06", 4.8, false, true],
];

export const SAMPLE_TREMORS: Tremor[] = EVENTS.map(([date, score, up, open]) => ({
  id: date,
  date,
  score,
  up,
  open,
  label: `Sample alert, ${date}, ${score}σ from normal`,
}));
