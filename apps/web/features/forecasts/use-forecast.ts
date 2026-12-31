import { useEffect, useState } from "react";
import { apiRequest, queryString } from "@/lib/api";
import { waitForJob, type Job } from "@/lib/jobs";
import { useSession } from "@/lib/session";
import { useIsGuest } from "@/lib/use-me";
import { useAction } from "@/lib/use-action";
import { useQuery } from "@/lib/use-query";
import type { ForecastRun, Horizon, ScopeType } from "./types";

const TYPING_PAUSE_MS = 350;

function useSettled(value: string): string {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), TYPING_PAUSE_MS);
    return () => clearTimeout(timer);
  }, [value]);
  return settled;
}

export function useForecast() {
  const { token, storeId } = useSession();
  const [horizon, setHorizon] = useState<Horizon>(14);
  const [scopeType, setScopeType] = useState<ScopeType>("store");
  const [name, setName] = useState("");
  const settledName = useSettled(name.trim());

  const connected = Boolean(token && storeId);
  const scopeKey = scopeType === "store" ? "all" : settledName;
  const latest = useQuery<ForecastRun>(
    connected && scopeKey ? [token, storeId, scopeType, scopeKey].join("|") : null,
    (signal) =>
      apiRequest(
        `/stores/${storeId}/forecasts?${queryString({ scope_type: scopeType, scope_key: scopeKey })}`,
        token,
        { signal }
      )
  );

  const guest = useIsGuest();
  const generating = useAction();
  // A guest can't write, so the request would only come back 403: never offer it.
  const ready = connected && !guest && (scopeType === "store" || (name.trim() !== "" && name.trim() === settledName));
  const generate = () =>
    generating.run(async () => {
      const job = await apiRequest<Job>(`/stores/${storeId}/forecast-runs`, token, {
        method: "POST",
        body: JSON.stringify({ horizon_days: horizon, scope_type: scopeType, scope_key: scopeKey }),
      });
      // Training runs on the worker; once it finishes, the new run is the latest for this scope.
      await waitForJob(job, token);
      await latest.reload();
    });

  return {
    connected,
    ready,
    horizon,
    setHorizon,
    scopeType,
    setScopeType: (next: ScopeType) => {
      setScopeType(next);
      setName("");
    },
    name,
    setName,
    run: latest.data?.run_id ? latest.data : null,
    loading: latest.loading,
    error: generating.error ?? latest.error,
    generate,
    busy: generating.busy,
  };
}
