const TWO_PLACES = { minimumFractionDigits: 2, maximumFractionDigits: 2 };

/** API money is in minor units (paise, cents). */
export function formatAmount(minor: number): string {
  return (minor / 100).toLocaleString(undefined, TWO_PLACES);
}

export function formatMoney(minor: number | null, currency: string): string {
  return minor === null ? "—" : `${currency} ${formatAmount(minor)}`;
}

export function formatMetric(metric: string, value: number): string {
  if (metric.endsWith("_rate")) return `${(value * 100).toFixed(1)}%`;
  return metric.endsWith("_minor") ? formatAmount(value) : value.toLocaleString();
}

export function formatPercent(fraction: number | null | undefined): string {
  return fraction == null ? "—" : `${(fraction * 100).toFixed(1)}%`;
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n.toLocaleString()} ${n === 1 ? one : many}`;
}

const compact = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 2 });
export const formatCompact = (n: number) => compact.format(n);

/* Dates are plain YYYY-MM-DD days, so they are read as UTC to stop them shifting. */
const day = (iso: string) => new Date(`${iso}T00:00:00Z`);

export function shortDate(iso: string): string {
  return day(iso).toLocaleDateString("en-GB", { day: "2-digit", month: "short", timeZone: "UTC" });
}

export const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
export const WEEKDAY_NAMES = [
  "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday",
];

/** Monday is 0. */
export const weekdayIndex = (iso: string) => (day(iso).getUTCDay() + 6) % 7;

export function addDays(iso: string, days: number): string {
  const d = day(iso);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

/** Today in the visitor's own timezone. */
export function today(): string {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60_000).toISOString().slice(0, 10);
}
