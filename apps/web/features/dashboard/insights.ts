import { formatMoney, shortDate, WEEKDAY_NAMES, weekdayIndex } from "@/lib/format";
import type { DashboardData, DayPoint } from "./types";

export interface Insight {
  key: string;
  figure: string;
  text: string;
}

const sum = (points: DayPoint[]) => points.reduce((total, p) => total + p.net_sales_minor, 0);

/** Plain sentences worked out from the figures on screen. Nothing here is estimated. */
export function findInsights({ kpis, points, products }: DashboardData): Insight[] {
  const found: Insight[] = [];
  const net = kpis.metrics.net_sales_minor;
  const money = (minor: number) => formatMoney(minor, kpis.currency);

  if (points.length > 1 && net > 0) {
    const best = points.reduce((a, b) => (b.net_sales_minor > a.net_sales_minor ? b : a));
    found.push({
      key: "best-day",
      figure: shortDate(best.date),
      text: `was the best day, with ${money(best.net_sales_minor)} net.`,
    });
  }

  const [top] = products;
  if (products.length > 1 && net > 0 && top.net_sales_minor > 0) {
    found.push({
      key: "top-product",
      figure: `${Math.round((top.net_sales_minor / net) * 100)}%`,
      text: `of net sales came from ${top.name}.`,
    });
  }

  // A weekday pattern needs at least two of every weekday to mean anything.
  if (points.length >= 14 && net > 0) {
    const averages = WEEKDAY_NAMES.map((name, i) => {
      const days = points.filter((p) => weekdayIndex(p.date) === i);
      return { name, average: sum(days) / days.length };
    });
    const strongest = averages.reduce((a, b) => (b.average > a.average ? b : a));
    found.push({
      key: "weekday",
      figure: `${strongest.name}s`,
      text: `sell the most, averaging ${money(Math.round(strongest.average))}.`,
    });
  }

  const { gross_sales_minor: gross, discount_minor, refunded_minor } = kpis.metrics;
  const given = discount_minor + refunded_minor;
  if (gross > 0 && given > 0) {
    found.push({
      key: "given-back",
      figure: `${((given / gross) * 100).toFixed(1)}%`,
      text: "of gross went to discounts and refunds.",
    });
  }
  return found.slice(0, 3);
}
