import { useEffect, useState } from "react";
import { apiDownload, apiRequest, queryString } from "@/lib/api";
import { presetRange, useDataRange } from "@/lib/data-range";
import { useSession } from "@/lib/session";
import { useAction } from "@/lib/use-action";
import { useQuery } from "@/lib/use-query";
import type { DashboardData, DayPoint, Filters, Kpis, RankedProduct } from "./types";

/** The days covered by the bundled mini store demo (onboarding). The end date is exclusive. */
export const DEMO_RANGE = { start: "2026-12-01", end: "2026-12-03" };
export const DEFAULT_DAYS = 30;

export function useDashboard() {
  const { token, storeId } = useSession();
  const dataRange = useDataRange();
  // Null until the store's order dates are known: the first figures shown are the last 30 days
  // of its data (ending on its latest order date, not today), or the mini store's demo days.
  const [chosen, setChosen] = useState<Filters | null>(null);

  useEffect(() => {
    if (chosen || !dataRange.settled) return;
    const { first, last } = dataRange.range ?? { first: null, last: null };
    const mini = first && last && first >= DEMO_RANGE.start && last < DEMO_RANGE.end;
    setChosen({ ...(mini ? DEMO_RANGE : presetRange(DEFAULT_DAYS, last)), category: "all" });
  }, [chosen, dataRange.settled, dataRange.range]);

  const filters: Filters = chosen ?? { ...presetRange(DEFAULT_DAYS, dataRange.range?.last), category: "all" };
  const { start, end, category } = filters;
  const rangeError =
    !start || !end
      ? "Pick a start and an end date."
      : end <= start
        ? "The end date must be after the start date."
        : null;

  const params = queryString({ start, end, category: category === "all" ? undefined : category });
  const base = `/stores/${storeId}`;
  const connected = Boolean(token && storeId);

  const query = useQuery<DashboardData>(
    connected && chosen && !rangeError ? `${token}|${base}?${params}` : null,
    async (signal) => {
      const [kpis, series, rank] = await Promise.all([
        apiRequest<Kpis>(`${base}/kpis?${params}`, token, { signal }),
        apiRequest<{ points: DayPoint[] }>(`${base}/timeseries?${params}`, token, { signal }),
        apiRequest<{ items: RankedProduct[]; categories: string[] }>(
          `${base}/products/rank?${params}`,
          token,
          { signal }
        ),
      ]);
      return { kpis, points: series.points, products: rank.items, categories: rank.categories };
    },
    { keepPrevious: true }
  );

  const exporting = useAction();
  const exportCsv = () =>
    exporting.run(() =>
      apiDownload(`${base}/exports?${params}`, token, `insightos_${start}_${end}.csv`)
    );

  return {
    ...query,
    loading: query.loading || (connected && !chosen),
    connected,
    filters,
    dataRange: dataRange.range,
    setFilters: (next: Partial<Filters>) => setChosen((prev) => ({ ...(prev ?? filters), ...next })),
    error: rangeError ?? query.error ?? exporting.error ?? dataRange.error,
    exportCsv,
    exporting: exporting.busy,
  };
}
