"use client";

import { useCallback, useEffect, useState } from "react";
import { apiRequest, type ImportRecord, type Store } from "@/lib/api";

const TIMEZONES = ["Asia/Kolkata", "UTC", "America/New_York", "Europe/London", "Asia/Singapore"];

export default function SettingsPage() {
  const [token, setToken] = useState("");
  const [storeId, setStoreId] = useState("");
  const [store, setStore] = useState<Store | null>(null);
  const [imports, setImports] = useState<ImportRecord[]>([]);

  const [storeName, setStoreName] = useState("");
  const [timezone, setTimezone] = useState("Asia/Kolkata");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const loadSettings = useCallback(async (t: string, s: string) => {
    if (!t || !s) return;
    try {
      const [st, impList] = await Promise.all([
        apiRequest<Store>(`/stores/${s}`, t),
        apiRequest<ImportRecord[]>(`/stores/${s}/imports`, t),
      ]);
      setStore(st);
      setStoreName(st.name);
      setTimezone(st.timezone);
      setImports(impList);
    } catch {
      // ignore initial load failure
    }
  }, []);

  useEffect(() => {
    const t = window.localStorage.getItem("insightos_token") ?? "";
    const s = window.localStorage.getItem("insightos_store_id") ?? "";
    setToken(t);
    setStoreId(s);
    if (t && s) {
      loadSettings(t, s);
    }
  }, [loadSettings]);

  async function handleSaveStore(e: React.FormEvent) {
    e.preventDefault();
    if (!token || !storeId) return;
    setError(null);
    setMessage(null);
    setBusy(true);
    try {
      const updated = await apiRequest<Store>(`/stores/${storeId}`, token, {
        method: "PATCH",
        body: JSON.stringify({ name: storeName, timezone }),
      });
      setStore(updated);
      setMessage(`Store updated (data_version v${updated.data_version}).`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update store.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteImport(importId: string) {
    if (!window.confirm("Remove this import and recompute store metrics?")) return;
    setError(null);
    setMessage(null);
    try {
      await apiRequest(`/imports/${importId}`, token, { method: "DELETE" });
      setMessage("Import removed and aggregates recomputed.");
      await loadSettings(token, storeId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete import.");
    }
  }

  async function handleDeleteWorkspace() {
    if (!store) return;
    if (
      !window.confirm(
        "Permanently delete this workspace and all its stores? This cannot be undone."
      )
    ) {
      return;
    }
    setError(null);
    try {
      await apiRequest(`/workspaces/${store.workspace_id}`, token, { method: "DELETE" });
      window.localStorage.removeItem("insightos_store_id");
      setStore(null);
      setMessage("Workspace deleted.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete workspace.");
    }
  }

  return (
    <div className="space-y-8">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Workspace & Store Settings</h1>
        <p className="mt-1 text-sm text-slate-600">
          Manage store reporting timezone, view data retention policies, and perform audited import
          or workspace deletion.
        </p>
      </div>

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          {error}
        </div>
      )}
      {message && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
          {message}
        </div>
      )}

      {store && (
        <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
          <h2 className="font-semibold text-slate-900">Store Configuration</h2>
          <form onSubmit={handleSaveStore} className="grid gap-4 sm:grid-cols-3 items-end">
            <div>
              <label className="block text-xs font-medium text-slate-600">Store Name</label>
              <input
                type="text"
                value={storeName}
                onChange={(e) => setStoreName(e.target.value)}
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600">
                Reporting Timezone
              </label>
              <select
                value={timezone}
                onChange={(e) => setTimezone(e.target.value)}
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
              >
                {TIMEZONES.map((tz) => (
                  <option key={tz} value={tz}>
                    {tz}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <button
                type="submit"
                disabled={busy}
                className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
              >
                Save Changes
              </button>
            </div>
          </form>
          <p className="text-xs text-slate-500">
            Single currency: <strong>{store.currency}</strong> • Current data version: v
            {store.data_version}
          </p>
        </section>
      )}

      <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-3">
        <h2 className="font-semibold text-slate-900">Data Retention Policy</h2>
        <ul className="list-disc pl-5 text-sm text-slate-600 space-y-1">
          <li>Raw CSV uploads in quarantine storage: retained for 30 days.</li>
          <li>AI Analyst chat sessions & messages: retained for 90 days.</li>
          <li>Security & data-management audit events: retained for 180 days.</li>
          <li>Full workspace deletion target: within 30 days including backup expiry.</li>
        </ul>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
        <h2 className="font-semibold text-slate-900">Import Management</h2>
        {imports.length === 0 ? (
          <p className="text-sm text-slate-500">No imports recorded for this store.</p>
        ) : (
          <div className="space-y-2">
            {imports.map((imp) => (
              <div
                key={imp.id}
                className="flex items-center justify-between rounded-lg border border-slate-200 px-4 py-2.5 text-sm"
              >
                <div>
                  <span className="font-mono text-xs">{imp.id}</span> •{" "}
                  <span className="font-medium">{imp.status}</span> (v{imp.data_version})
                </div>
                {imp.status !== "canceled" && (
                  <button
                    type="button"
                    onClick={() => handleDeleteImport(imp.id)}
                    className="rounded border border-red-300 px-3 py-1 text-xs font-medium text-red-700 hover:bg-red-50"
                  >
                    Remove Import
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      {store && (
        <section className="rounded-xl border border-red-200 bg-red-50 p-6 space-y-3">
          <h2 className="font-semibold text-red-900">Danger Zone</h2>
          <p className="text-sm text-red-800">
            Deleting the workspace immediately revokes access and schedules all tenant records for
            removal.
          </p>
          <button
            type="button"
            onClick={handleDeleteWorkspace}
            className="rounded-md bg-red-700 px-4 py-2 text-sm font-medium text-white hover:bg-red-800"
          >
            Delete Workspace
          </button>
        </section>
      )}
    </div>
  );
}
