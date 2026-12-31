import { useEffect, useRef, useState } from "react";
import { apiDownload, apiRequest, queryString } from "@/lib/api";
import { addDays, today } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useAction } from "@/lib/use-action";
import { useQuery } from "@/lib/use-query";
import type { AnalyticsFilters, Context, Section } from "./types";

export const PERIOD_DAYS = 30;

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

export function useAnalytics<T extends Context>(section: Section) {
  const { token, storeId } = useSession();
  const end = addDays(today(), 1);
  const [filters, setFilters] = useState<AnalyticsFilters>({
    start: addDays(end, -PERIOD_DAYS),
    end,
    category: "all",
    region: "all",
    compare: "previous",
    granularity: "day",
  });
  const [table, setTable] = useState({ sort: "net_sales", descending: true, offset: 0, search: "" });
  const limit = 25;
  const rangeError = !filters.start || !filters.end ? "Pick a start and an end date." : filters.end <= filters.start ? "The end date must be after the start date." : null;
  const base = `/stores/${storeId}`;
  const connected = Boolean(token && storeId);
  const extra = section === "products"
    ? { sort: table.sort, descending: table.descending, offset: table.offset, limit, search: table.search || undefined }
    : {};
  const params = filtersQuery(filters, extra);

  const query = useQuery<T>(
    connected && !rangeError ? `${token}|${base}/analytics/${section}?${params}` : null,
    (signal) => apiRequest<T>(`${base}/analytics/${section}?${params}`, token, { signal }),
    { keepPrevious: true }
  );

  // A store whose data ends before today (the demo store, an old export): start on its last
  // 30 days instead of an empty month. Only once, so a range the visitor picks is kept.
  const moved = useRef(false);
  useEffect(() => {
    const last = query.data?.data_range?.last;
    if (moved.current || !last) return;
    moved.current = true;
    if (last < filters.start) {
      const stop = addDays(last, 1);
      setFilters((f) => ({ ...f, start: addDays(stop, -PERIOD_DAYS), end: stop }));
    }
  }, [query.data, filters.start]);

  const exporting = useAction();
  const exportCsv = (name: "products" | "revenue" | "categories" | "regions") =>
    exporting.run(() =>
      apiDownload(`${base}/analytics-exports/${name}?${filtersQuery(filters)}`, token,
        `insightos_${name}_${filters.start}_${filters.end}.csv`)
    );

  return {
    ...query,
    connected,
    filters,
    setFilters: (next: Partial<AnalyticsFilters>) => {
      setFilters((prev) => ({ ...prev, ...next }));
      setTable((t) => ({ ...t, offset: 0 }));
    },
    table,
    limit,
    setTable: (next: Partial<typeof table>) => setTable((t) => ({ ...t, ...next })),
    error: rangeError ?? query.error ?? exporting.error,
    exportCsv,
    exporting: exporting.busy,
  };
}
