import { useState } from "react";
import { apiDownload, apiRequest, queryString } from "@/lib/api";
import { useSession } from "@/lib/session";
import { useAction } from "@/lib/use-action";
import { useQuery } from "@/lib/use-query";
import type { DashboardData, DayPoint, Filters, Kpis, RankedProduct } from "./types";

/** Starts on the days covered by the demo store. The end date is exclusive. */
export const DEMO_RANGE = { start: "2026-12-01", end: "2026-12-03" };

export function useDashboard() {
  const { token, storeId } = useSession();
  const [filters, setFilters] = useState<Filters>({ ...DEMO_RANGE, category: "all" });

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
    connected && !rangeError ? `${token}|${base}?${params}` : null,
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
    connected,
    filters,
    setFilters: (next: Partial<Filters>) => setFilters((prev) => ({ ...prev, ...next })),
    error: rangeError ?? query.error ?? exporting.error,
    exportCsv,
    exporting: exporting.busy,
  };
}
