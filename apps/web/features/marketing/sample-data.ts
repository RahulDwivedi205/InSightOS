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

export interface SampleAlert {
  date: string;
  metric: "net_sales_minor" | "units";
  /** What the day brought, and the median of the same weekday over recent weeks. */
  observed: number;
  expected: number;
  /** Robust z-score: how far outside the day's normal spread. Sets the mark's height. */
  score: number;
  severity: "low" | "medium" | "high";
  status: "open" | "acknowledged" | "dismissed";
  /** What a merchant would look at first: the sample's explanation, not a diagnosis. */
  context: string;
}

export const SAMPLE_ALERTS: SampleAlert[] = [
  { date: "2026-10-09", metric: "net_sales_minor", observed: 3110000, expected: 4820000, score: 3.4, severity: "medium", status: "acknowledged", context: "A payment-gateway outage between 14:00 and 17:00 left the afternoon empty." },
  { date: "2026-10-24", metric: "units", observed: 262, expected: 140, score: 4.1, severity: "high", status: "acknowledged", context: "The Diwali gift-box promotion went live; Drinkware made most of the jump." },
  { date: "2026-11-08", metric: "net_sales_minor", observed: 3640000, expected: 4710000, score: 3.2, severity: "medium", status: "dismissed", context: "A planned site maintenance window. Dismissed as expected." },
  { date: "2026-11-27", metric: "net_sales_minor", observed: 13920000, expected: 4980000, score: 9.6, severity: "high", status: "open", context: "Black Friday: three times a normal Friday, led by the French Press." },
  { date: "2026-11-30", metric: "units", observed: 231, expected: 152, score: 5.3, severity: "high", status: "acknowledged", context: "The Cyber Monday discount code was shared by a large newsletter." },
  { date: "2026-12-06", metric: "net_sales_minor", observed: 2950000, expected: 4560000, score: 4.8, severity: "medium", status: "open", context: "The best-selling mug went out of stock on Friday night." },
];

export const SAMPLE_TREMORS: Tremor[] = SAMPLE_ALERTS.map((a) => ({
  id: a.date,
  date: a.date,
  score: a.score,
  up: a.observed > a.expected,
  open: a.status === "open",
  label: `Sample alert, ${a.date}, ${a.metric === "units" ? "units sold" : "net sales"} ${
    a.observed > a.expected ? "spike" : "drop"
  }, ${a.score}σ from normal`,
}));
