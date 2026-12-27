import { useState } from "react";
import { apiRequest, queryString } from "@/lib/api";
import { waitForJob, type Job } from "@/lib/jobs";
import { plural } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useAction } from "@/lib/use-action";
import { useQuery } from "@/lib/use-query";
import type { AlertItem, AlertStatus } from "./types";

export function useAlerts() {
  const { token, storeId } = useSession();
  const [filter, setFilter] = useState<"all" | AlertStatus>("all");
  const [message, setMessage] = useState<string | null>(null);
  const connected = Boolean(token && storeId);

  const list = useQuery<AlertItem[]>(
    connected ? [token, storeId, filter].join("|") : null,
    async (signal) => {
      const qs = queryString({ status: filter === "all" ? undefined : filter });
      const res = await apiRequest<{ items: AlertItem[] }>(
        `/stores/${storeId}/anomalies${qs && `?${qs}`}`,
        token,
        { signal }
      );
      return res.items;
    }
  );

  const scan = useAction();
  const detect = () =>
    scan.run(async () => {
      setMessage(null);
      const job = await apiRequest<Job>(`/stores/${storeId}/anomalies/detect`, token, {
        method: "POST",
      });
      const finished = await waitForJob(job, token);
      const found = Number(finished.result?.detected_count ?? 0);
      const older = Number(finished.result?.backfill_count ?? 0);
      const history = older ? ` ${plural(older, "earlier event")} in your history, marked Historical.` : "";
      setMessage((found ? `${plural(found, "new alert")} found.` : "Scan finished. No new alerts.") + history);
      await list.reload();
    });

  const update = useAction();
  const setStatus = (id: string, status: AlertStatus) =>
    update.run(async () => {
      await apiRequest(`/anomalies/${id}`, token, { method: "PATCH", body: JSON.stringify({ status }) });
      await list.reload();
    });

  return {
    connected,
    alerts: list.data ?? [],
    loaded: list.data !== null,
    filter,
    setFilter,
    detect,
    scanning: scan.busy,
    setStatus,
    updating: update.busy,
    message,
    error: scan.error ?? update.error ?? list.error,
  };
}
