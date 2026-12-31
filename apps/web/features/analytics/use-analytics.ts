import { useEffect, useState } from "react";
import { apiDownload, apiRequest, queryString } from "@/lib/api";
import { presetRange, useDataRange } from "@/lib/data-range";
import { useSession } from "@/lib/session";
import { useAction } from "@/lib/use-action";
import { useQuery } from "@/lib/use-query";
import type { AnalyticsFilters, Compare, Granularity, Section } from "./types";
import { tagSection, type Tagged } from "./validate";

export const PERIOD_DAYS = 30;
const SECTIONS: Section[] = ["overview", "revenue", "customers", "products", "orders"];
const COMPARES: Compare[] = ["previous", "yoy", "none"];
const GRANULARITIES: Granularity[] = ["day", "week", "month"];
const DAY = /^\d{4}-\d{2}-\d{2}$/;
const DEFAULT_TABLE = { sort: "net_sales", descending: true, offset: 0, search: "" };

export function filtersQuery(f: AnalyticsFilters, extra: Record<string, string | number | boolean | undefined> = {}) {
  // queryString drops falsy values, so numbers and booleans travel as text ("false", "0").
  const text = Object.fromEntries(
    Object.entries(extra).map(([k, v]) => [k, v === undefined ? undefined : String(v)])
  );
  return queryString({
    start: f.start,
    end: f.end,
    category: f.category === "all" ? undefined : f.category,
    region: f.region === "all" ? undefined : f.region,
    compare: f.compare,
    granularity: f.granularity,
    ...text,
  });
}

/** What the page's address says: a link from an insight, or the visitor's last view before a refresh. */
export interface AnalyticsUrl {
  section: Section;
  filters: Partial<AnalyticsFilters>;
  sort?: string;
  descending?: boolean;
  /** A category the linking insight is about, picked out in the category table. */
  focus?: string;
}

export function readAnalyticsUrl(search: string): AnalyticsUrl {
  const q = new URLSearchParams(search);
  const pick = <T extends string>(name: string, allowed: readonly T[]) => {
    const v = q.get(name);
    return v && (allowed as readonly string[]).includes(v) ? (v as T) : undefined;
  };
  const filters: Partial<AnalyticsFilters> = {};
  const start = q.get("start");
  const end = q.get("end");
  if (start && end && DAY.test(start) && DAY.test(end) && end > start) Object.assign(filters, { start, end });
  if (q.get("category")) filters.category = q.get("category")!;
  if (q.get("region")) filters.region = q.get("region")!;
  const compare = pick("compare", COMPARES);
  if (compare) filters.compare = compare;
  const granularity = pick("granularity", GRANULARITIES);
  if (granularity) filters.granularity = granularity;
  const desc = q.get("descending");
  return {
    section: pick("section", SECTIONS) ?? "overview",
    filters,
    sort: q.get("sort") || undefined,
    descending: desc === null ? undefined : desc !== "false",
    focus: q.get("focus") || undefined,
  };
}

export function analyticsUrl(
  section: Section,
  f: AnalyticsFilters,
  table: { sort: string; descending: boolean } = DEFAULT_TABLE,
  focus?: string
): string {
  return `section=${encodeURIComponent(section)}&${filtersQuery(f, {
    sort: section === "products" && table.sort !== DEFAULT_TABLE.sort ? table.sort : undefined,
    descending: section === "products" && !table.descending ? false : undefined,
    focus,
  })}`;
}

/** The section an analytics request key is for ("…/analytics/revenue?…" is "revenue"). */
export const sectionOfKey = (key: string) => /\/analytics\/([a-z]+)\?/.exec(key)?.[1] ?? null;

/** Keep the last answer on screen while a new one loads only if it is for the same section. */
export const sameSection = (previousKey: string, nextKey: string) =>
  sectionOfKey(previousKey) !== null && sectionOfKey(previousKey) === sectionOfKey(nextKey);

export function useAnalytics() {
  const { token, storeId } = useSession();
  const dataRange = useDataRange();
  const [url, setUrl] = useState<AnalyticsUrl | null>(null);
  const [section, setSection] = useState<Section>("overview");
  const [filters, setFilters] = useState<AnalyticsFilters | null>(null);
  const [table, setTable] = useState(DEFAULT_TABLE);
  const limit = 25;

  // The address first (an insight's link, or a refresh), read once in the browser.
  useEffect(() => {
    const parsed = readAnalyticsUrl(window.location.search);
    setUrl(parsed);
    setSection(parsed.section);
    setTable((t) => ({
      ...t,
      sort: parsed.sort ?? t.sort,
      descending: parsed.descending ?? t.descending,
    }));
  }, []);

  // Then the period: the address's dates, else the last 30 days of the store's data.
  useEffect(() => {
    if (!url || filters) return;
    if (!url.filters.start && !dataRange.settled) return;
    const range = presetRange(PERIOD_DAYS, dataRange.range?.last);
    setFilters({
      start: range.start,
      end: range.end,
      category: "all",
      region: "all",
      compare: "previous",
      granularity: "day",
      ...url.filters,
    });
  }, [url, filters, dataRange.settled, dataRange.range]);

  // Keep the address in step, so a refresh or a shared link shows the same figures.
  const focus = url?.focus;
  useEffect(() => {
    if (!filters) return;
    const next = `${window.location.pathname}?${analyticsUrl(section, filters, table, focus)}`;
    if (next !== `${window.location.pathname}${window.location.search}`) {
      window.history.replaceState(window.history.state, "", next);
    }
  }, [section, filters, table, focus]);

  const f = filters;
  const rangeError = !f
    ? null
    : !f.start || !f.end
      ? "Pick a start and an end date."
      : f.end <= f.start
        ? "The end date must be after the start date."
        : null;
  const base = `/stores/${storeId}`;
  const connected = Boolean(token && storeId);
  const extra = section === "products"
    ? { sort: table.sort, descending: table.descending, offset: table.offset, limit, search: table.search || undefined }
    : {};
  const params = f ? filtersQuery(f, extra) : "";
  const path = `${base}/analytics/${section}?${params}`;

  const query = useQuery<Tagged>(
    connected && f && !rangeError ? `${token}|${path}` : null,
    async (signal) => tagSection(section, await apiRequest<unknown>(path, token, { signal })),
    { keepPrevious: sameSection }
  );
  // Belt and braces: a view only ever gets an answer fetched and checked for its own section.
  const view = query.data && query.data.section === section ? query.data : null;

  const exporting = useAction();
  const exportCsv = (name: "products" | "revenue" | "categories" | "regions") =>
    f &&
    exporting.run(() =>
      apiDownload(`${base}/analytics-exports/${name}?${filtersQuery(f)}`, token,
        `insightos_${name}_${f.start}_${f.end}.csv`)
    );

  return {
    connected,
    section,
    setSection: (next: Section) => {
      setSection(next);
      setTable((t) => ({ ...t, offset: 0 }));
    },
    view,
    loading: query.loading || (connected && !f),
    queryError: query.error,
    reload: query.reload,
    filters: f,
    dataRange: dataRange.range,
    focus,
    setFilters: (next: Partial<AnalyticsFilters>) => {
      setFilters((prev) => (prev ? { ...prev, ...next } : prev));
      setTable((t) => ({ ...t, offset: 0 }));
    },
    table,
    limit,
    setTable: (next: Partial<typeof table>) => setTable((t) => ({ ...t, ...next })),
    error: rangeError ?? exporting.error ?? dataRange.error,
    exportCsv,
    exporting: exporting.busy,
  };
}
