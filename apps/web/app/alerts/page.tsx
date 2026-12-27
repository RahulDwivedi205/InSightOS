"use client";

import { useCallback, useEffect, useState } from "react";
import { apiRequest } from "@/lib/api";
import { describeJob, waitForJob, type JobRecord } from "@/lib/jobs";

interface AnomalyItem {
  id: string;
  event_date: string;
  scope_type: string;
  scope_key: string;
  metric: string;
  observed: number;
  expected: number;
  score: number;
  severity: "low" | "medium" | "high";
  status: "open" | "acknowledged" | "dismissed";
  evidence: {
    rule?: string;
    direction?: string;
    deviation_pct?: number | null;
    lookback_samples?: number;
    top_contributors?: Array<{ sku: string; units: number; net_sales_minor: number }>;
    note?: string;
  };
}

export default function AlertsPage() {
  const [token, setToken] = useState("");
  const [storeId, setStoreId] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [alerts, setAlerts] = useState<AnomalyItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [jobNote, setJobNote] = useState<string | null>(null);

  const loadAlerts = useCallback(async (t: string, s: string, st: string) => {
    if (!t || !s) return;
    try {
      const qs = st !== "all" ? `?status=${encodeURIComponent(st)}` : "";
      const res = await apiRequest<{ items: AnomalyItem[] }>(`/stores/${s}/anomalies${qs}`, t);
      setAlerts(res.items);
    } catch {
      // ignore initial load error
    }
  }, []);

  useEffect(() => {
    const t = window.localStorage.getItem("insightos_token") ?? "";
    const s = window.localStorage.getItem("insightos_store_id") ?? "";
    setToken(t);
    setStoreId(s);
    if (t && s) {
      loadAlerts(t, s, statusFilter);
    }
  }, [loadAlerts, statusFilter]);

  async function handleDetect() {
    if (!token || !storeId) return;
    setError(null);
    setBusy(true);
    try {
      const job = await apiRequest<JobRecord>(`/stores/${storeId}/anomalies/detect`, token, {
        method: "POST",
      });
      setJobNote(describeJob(job));
      await waitForJob(job, token, { onProgress: (j) => setJobNote(describeJob(j)) });
      await loadAlerts(token, storeId, statusFilter);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Anomaly detection failed.");
    } finally {
      setJobNote(null);
      setBusy(false);
    }
  }

  async function handleUpdateStatus(id: string, nextStatus: "acknowledged" | "dismissed") {
    setError(null);
    try {
      await apiRequest(`/anomalies/${id}`, token, {
        method: "PATCH",
        body: JSON.stringify({ status: nextStatus }),
      });
      await loadAlerts(token, storeId, statusFilter);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update alert.");
    }
  }

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Anomaly Alerts</h1>
          <p className="mt-1 text-sm text-slate-600">
            Same-weekday median/MAD baseline detection for unusual daily sales or unit movements.
          </p>
        </div>

        <div className="flex items-center gap-3">
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-md border border-slate-300 bg-white px-3 py-2 text-sm"
          >
            <option value="all">All Statuses</option>
            <option value="open">Open</option>
            <option value="acknowledged">Acknowledged</option>
            <option value="dismissed">Dismissed</option>
          </select>
          <button
            type="button"
            disabled={busy || !token || !storeId}
            onClick={handleDetect}
            className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
          >
            {busy ? "Scanning..." : "Run Anomaly Detection"}
          </button>
        </div>
      </div>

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

      {alerts.length === 0 ? (
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-sm text-slate-500">
          No anomaly alerts found for this filter.
        </div>
      ) : (
        <div className="space-y-4">
          {alerts.map((a) => (
            <div
              key={a.id}
              className="rounded-xl border border-slate-200 bg-white p-6 space-y-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-3">
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-xs font-semibold uppercase ${
                      a.severity === "high"
                        ? "bg-red-100 text-red-800"
                        : a.severity === "medium"
                          ? "bg-amber-100 text-amber-800"
                          : "bg-slate-100 text-slate-700"
                    }`}
                  >
                    {a.severity}
                  </span>
                  <span className="font-mono text-sm font-semibold text-slate-900">
                    {a.event_date}
                  </span>
                  <span className="text-sm text-slate-600">
                    {a.metric} ({a.evidence.direction ?? "deviation"})
                  </span>
                </div>

                <div className="flex items-center gap-2 text-xs">
                  <span className="rounded bg-slate-100 px-2 py-1 font-medium text-slate-700">
                    {a.status}
                  </span>
                  {a.status === "open" && (
                    <>
                      <button
                        type="button"
                        onClick={() => handleUpdateStatus(a.id, "acknowledged")}
                        className="rounded border border-slate-300 px-2.5 py-1 hover:bg-slate-50"
                      >
                        Acknowledge
                      </button>
                      <button
                        type="button"
                        onClick={() => handleUpdateStatus(a.id, "dismissed")}
                        className="rounded border border-slate-300 px-2.5 py-1 text-slate-500 hover:bg-slate-50"
                      >
                        Dismiss
                      </button>
                    </>
                  )}
                </div>
              </div>

              <div className="grid grid-cols-2 gap-4 sm:grid-cols-4 text-sm">
                <div>
                  <span className="text-xs text-slate-500">Observed</span>
                  <div className="font-semibold">{a.observed.toLocaleString()}</div>
                </div>
                <div>
                  <span className="text-xs text-slate-500">Expected (Median)</span>
                  <div className="font-semibold">{a.expected.toLocaleString()}</div>
                </div>
                <div>
                  <span className="text-xs text-slate-500">Deviation</span>
                  <div className="font-semibold">
                    {a.evidence.deviation_pct != null ? `${a.evidence.deviation_pct}%` : "—"}
                  </div>
                </div>
                <div>
                  <span className="text-xs text-slate-500">Robust Score</span>
                  <div className="font-semibold">{a.score}σ</div>
                </div>
              </div>

              {a.evidence.note && (
                <p className="text-xs text-slate-500">{a.evidence.note}</p>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
