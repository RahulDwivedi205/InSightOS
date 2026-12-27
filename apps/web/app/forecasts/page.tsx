"use client";

import { useCallback, useEffect, useState } from "react";
import { apiRequest } from "@/lib/api";
import { describeJob, waitForJob, type JobRecord } from "@/lib/jobs";

interface ForecastPoint {
  forecast_date: string;
  point_units: number;
  lower_units: number | null;
  upper_units: number | null;
}

interface ForecastRunResponse {
  run_id: string | null;
  algorithm: string | null;
  version?: string;
  cutoff_date?: string;
  data_version?: number;
  metrics: {
    eligible?: boolean;
    observations?: number;
    nonzero_days?: number;
    horizon_days?: number;
    wape?: number | null;
    baseline_wape?: number | null;
    mae?: number | null;
    signed_bias?: number | null;
    calibrated_80_interval?: boolean;
    limitations?: string[];
  };
  points: ForecastPoint[];
}

export default function ForecastsPage() {
  const [token, setToken] = useState("");
  const [storeId, setStoreId] = useState("");
  const [horizon, setHorizon] = useState<7 | 14 | 30>(14);
  const [scopeType, setScopeType] = useState<"store" | "category" | "sku">("store");
  const [scopeKey, setScopeKey] = useState("all");

  const [forecast, setForecast] = useState<ForecastRunResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [jobNote, setJobNote] = useState<string | null>(null);

  const loadLatest = useCallback(async (t: string, s: string, st: string, sk: string) => {
    if (!t || !s) return;
    try {
      const data = await apiRequest<ForecastRunResponse>(
        `/stores/${s}/forecasts?scope_type=${encodeURIComponent(st)}&scope_key=${encodeURIComponent(sk)}`,
        t
      );
      setForecast(data);
    } catch {
      // ignore initial empty state
    }
  }, []);

  useEffect(() => {
    const t = window.localStorage.getItem("insightos_token") ?? "";
    const s = window.localStorage.getItem("insightos_store_id") ?? "";
    setToken(t);
    setStoreId(s);
    if (t && s) {
      loadLatest(t, s, scopeType, scopeKey);
    }
  }, [loadLatest, scopeType, scopeKey]);

  async function handleGenerate() {
    if (!token || !storeId) return;
    setError(null);
    setBusy(true);
    try {
      const key = scopeKey.trim() || "all";
      const job = await apiRequest<JobRecord>(`/stores/${storeId}/forecast-runs`, token, {
        method: "POST",
        body: JSON.stringify({ horizon_days: horizon, scope_type: scopeType, scope_key: key }),
      });
      setJobNote(describeJob(job));
      await waitForJob(job, token, { onProgress: (j) => setJobNote(describeJob(j)) });
      await loadLatest(token, storeId, scopeType, key);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to generate forecast.");
    } finally {
      setJobNote(null);
      setBusy(false);
    }
  }

  return (
    <div className="space-y-8">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Demand Forecasts</h1>
        <p className="mt-1 text-sm text-slate-600">
          Generate 7, 14, or 30-day daily unit forecasts with walk-forward evaluation metrics and
          calibrated 80% intervals when eligible.
        </p>
      </div>

      <section className="flex flex-wrap items-end gap-4 rounded-xl border border-slate-200 bg-white p-4">
        <div>
          <label className="block text-xs font-medium text-slate-600">Horizon</label>
          <select
            value={horizon}
            onChange={(e) => setHorizon(Number(e.target.value) as 7 | 14 | 30)}
            className="mt-1 rounded-md border border-slate-300 px-3 py-1.5 text-sm"
          >
            <option value={7}>7 Days</option>
            <option value={14}>14 Days</option>
            <option value={30}>30 Days</option>
          </select>
        </div>

        <div>
          <label className="block text-xs font-medium text-slate-600">Scope</label>
          <select
            value={scopeType}
            onChange={(e) => {
              const next = e.target.value as "store" | "category" | "sku";
              setScopeType(next);
              if (next === "store") setScopeKey("all");
              else if (scopeKey === "all") setScopeKey("");
            }}
            className="mt-1 rounded-md border border-slate-300 px-3 py-1.5 text-sm"
          >
            <option value="store">Store Total</option>
            <option value="category">Category</option>
            <option value="sku">SKU</option>
          </select>
        </div>

        {scopeType !== "store" && (
          <div>
            <label className="block text-xs font-medium text-slate-600">
              {scopeType === "category" ? "Category Name" : "SKU Code"}
            </label>
            <input
              type="text"
              value={scopeKey}
              onChange={(e) => setScopeKey(e.target.value)}
              placeholder={scopeType === "category" ? "e.g. Drinkware" : "e.g. SKU-A"}
              className="mt-1 rounded-md border border-slate-300 px-3 py-1.5 text-sm"
            />
          </div>
        )}

        <button
          type="button"
          disabled={busy || !token || !storeId}
          onClick={handleGenerate}
          className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
        >
          {busy ? "Forecasting..." : "Generate Forecast"}
        </button>
      </section>

      {jobNote && (
        <p
          role="status"
          aria-live="polite"
          className="rounded-lg border border-sky-200 bg-sky-50 px-4 py-2 text-sm text-sky-800"
        >
          {jobNote}
        </p>
      )}

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          {error}
        </div>
      )}

      {forecast && forecast.run_id && (
        <>
          <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div>
                <h2 className="font-semibold text-slate-900">
                  Model Status: <span className="font-mono text-sm">{forecast.algorithm}</span>
                </h2>
                <p className="text-xs text-slate-500">
                  Training cutoff: {forecast.cutoff_date} • Data version v{forecast.data_version} •
                  Observations: {forecast.metrics.observations ?? 0} days (
                  {forecast.metrics.nonzero_days ?? 0} nonzero)
                </p>
              </div>
              <span
                className={`rounded-full px-3 py-1 text-xs font-medium ${
                  forecast.metrics.eligible
                    ? "bg-emerald-100 text-emerald-800"
                    : "bg-amber-100 text-amber-800"
                }`}
              >
                {forecast.metrics.eligible ? "Eligible (Calibrated)" : "Fallback / Sparse"}
              </span>
            </div>

            {forecast.metrics.eligible && (
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 text-sm">
                <div className="rounded-lg bg-slate-50 p-3">
                  <div className="text-xs text-slate-500">WAPE</div>
                  <div className="font-semibold">
                    {forecast.metrics.wape != null
                      ? `${(forecast.metrics.wape * 100).toFixed(1)}%`
                      : "—"}
                  </div>
                </div>
                <div className="rounded-lg bg-slate-50 p-3">
                  <div className="text-xs text-slate-500">Baseline WAPE</div>
                  <div className="font-semibold">
                    {forecast.metrics.baseline_wape != null
                      ? `${(forecast.metrics.baseline_wape * 100).toFixed(1)}%`
                      : "—"}
                  </div>
                </div>
                <div className="rounded-lg bg-slate-50 p-3">
                  <div className="text-xs text-slate-500">MAE (units/day)</div>
                  <div className="font-semibold">{forecast.metrics.mae ?? "—"}</div>
                </div>
                <div className="rounded-lg bg-slate-50 p-3">
                  <div className="text-xs text-slate-500">Signed Bias</div>
                  <div className="font-semibold">
                    {forecast.metrics.signed_bias != null
                      ? `${(forecast.metrics.signed_bias * 100).toFixed(1)}%`
                      : "—"}
                  </div>
                </div>
              </div>
            )}

            {forecast.metrics.limitations && forecast.metrics.limitations.length > 0 && (
              <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900 space-y-1">
                <div className="font-semibold">Limitations & Assumptions</div>
                {forecast.metrics.limitations.map((lim, i) => (
                  <p key={i}>• {lim}</p>
                ))}
              </div>
            )}
          </section>

          <section className="rounded-xl border border-slate-200 bg-white p-6">
            <h2 className="mb-4 font-semibold text-slate-900">Forecasted Daily Units</h2>
            {forecast.points.length === 0 ? (
              <p className="text-sm text-slate-500">No forecast points generated.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-slate-200 text-xs text-slate-500">
                    <tr>
                      <th className="py-2 pr-4">Date</th>
                      <th className="py-2 pr-4 text-right">Point Estimate (Units)</th>
                      <th className="py-2 text-right">80% Interval</th>
                    </tr>
                  </thead>
                  <tbody>
                    {forecast.points.map((pt) => (
                      <tr key={pt.forecast_date} className="border-b border-slate-100">
                        <td className="py-2 pr-4 font-mono text-xs">{pt.forecast_date}</td>
                        <td className="py-2 pr-4 text-right font-semibold">{pt.point_units}</td>
                        <td className="py-2 text-right text-xs text-slate-600">
                          {pt.lower_units != null && pt.upper_units != null
                            ? `${pt.lower_units} – ${pt.upper_units}`
                            : "Uncalibrated"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
}
