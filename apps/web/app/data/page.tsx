"use client";

import { useEffect, useState } from "react";
import { apiRequest, type ImportRecord } from "@/lib/api";
import { describeJob, waitForJob, type ImportJobResponse } from "@/lib/jobs";

const FILE_KINDS = ["orders", "order_items", "products", "refunds"] as const;
type FileKind = (typeof FILE_KINDS)[number];

export default function DataPage() {
  const [token, setToken] = useState("");
  const [storeId, setStoreId] = useState("");
  const [files, setFiles] = useState<Partial<Record<FileKind, File>>>({});
  const [activeImport, setActiveImport] = useState<ImportRecord | null>(null);
  const [history, setHistory] = useState<ImportRecord[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [jobNote, setJobNote] = useState<string | null>(null);

  useEffect(() => {
    const t = window.localStorage.getItem("insightos_token") ?? "";
    const s = window.localStorage.getItem("insightos_store_id") ?? "";
    setToken(t);
    setStoreId(s);
    if (t && s) {
      apiRequest<ImportRecord[]>(`/stores/${s}/imports`, t)
        .then(setHistory)
        .catch(() => {});
    }
  }, []);

  async function refreshHistory(t: string, s: string) {
    if (!t || !s) return;
    const list = await apiRequest<ImportRecord[]>(`/stores/${s}/imports`, t);
    setHistory(list);
  }

  async function handleUploadAndValidate(e: React.FormEvent) {
    e.preventDefault();
    if (!token || !storeId) {
      setError("Missing auth token or Store ID. Complete Onboarding first.");
      return;
    }
    const selectedKinds = FILE_KINDS.filter((k) => files[k]);
    if (selectedKinds.length === 0) {
      setError("Select at least one CSV file to upload.");
      return;
    }

    setError(null);
    setBusy(true);
    try {
      const imp = await apiRequest<ImportRecord>(`/stores/${storeId}/imports`, token, {
        method: "POST",
        headers: { "Idempotency-Key": `ui-${Date.now()}` },
        body: JSON.stringify({
          mode: "upsert",
          files: selectedKinds.map((k) => ({ kind: k, filename: files[k]!.name })),
        }),
      });

      for (const kind of selectedKinds) {
        const form = new FormData();
        form.append("file", files[kind]!);
        await apiRequest<ImportRecord>(`/imports/${imp.id}/files/${kind}`, token, {
          method: "POST",
          body: form,
        });
      }

      const queued = await apiRequest<ImportJobResponse>(`/imports/${imp.id}/validate`, token, {
        method: "POST",
      });
      setActiveImport(queued.import);
      if (queued.job) {
        setJobNote(describeJob(queued.job));
        // A failed validation is not an error here: the import carries the row-level errors.
        await waitForJob(queued.job, token, { onProgress: (j) => setJobNote(describeJob(j)) }).catch(
          () => undefined
        );
      }
      setActiveImport(await apiRequest<ImportRecord>(`/imports/${imp.id}`, token));
      await refreshHistory(token, storeId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload & validation failed.");
    } finally {
      setJobNote(null);
      setBusy(false);
    }
  }

  async function handleConfirm() {
    if (!activeImport) return;
    setError(null);
    setBusy(true);
    try {
      const queued = await apiRequest<ImportJobResponse>(
        `/imports/${activeImport.id}/confirm`,
        token,
        { method: "POST" }
      );
      setActiveImport(queued.import);
      if (queued.job) {
        setJobNote(describeJob(queued.job));
        await waitForJob(queued.job, token, { onProgress: (j) => setJobNote(describeJob(j)) });
      }
      setActiveImport(await apiRequest<ImportRecord>(`/imports/${activeImport.id}`, token));
      await refreshHistory(token, storeId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to confirm import.");
    } finally {
      setJobNote(null);
      setBusy(false);
    }
  }

  const validationErrors = activeImport?.counts?.validation_errors ?? [];

  return (
    <div className="space-y-8">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Data & CSV Imports</h1>
        <p className="mt-1 text-sm text-slate-600">
          Upload canonical CSV files, review validation previews and row-level errors, and commit
          idempotently.
        </p>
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

      <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <h2 className="font-semibold text-slate-900">Upload CSV Files</h2>
          <input
            type="text"
            value={storeId}
            onChange={(e) => {
              setStoreId(e.target.value);
              window.localStorage.setItem("insightos_store_id", e.target.value);
            }}
            placeholder="Store UUID"
            className="w-72 rounded-md border border-slate-300 px-3 py-1.5 text-xs"
          />
        </div>

        <form onSubmit={handleUploadAndValidate} className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {FILE_KINDS.map((kind) => (
              <label
                key={kind}
                className="block rounded-lg border border-dashed border-slate-300 p-4 text-sm hover:border-slate-400"
              >
                <span className="block font-medium text-slate-800">{kind}.csv</span>
                <input
                  type="file"
                  accept=".csv,text/csv"
                  onChange={(e) =>
                    setFiles((prev) => ({ ...prev, [kind]: e.target.files?.[0] }))
                  }
                  className="mt-2 block w-full text-xs text-slate-600"
                />
              </label>
            ))}
          </div>

          <button
            type="submit"
            disabled={busy}
            className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
          >
            {busy ? "Processing..." : "Upload & Validate"}
          </button>
        </form>
      </section>

      {activeImport && (
        <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="font-semibold text-slate-900">Validation Preview</h2>
              <p className="text-xs text-slate-500">
                Import ID: {activeImport.id} • Status: <strong>{activeImport.status}</strong>
              </p>
            </div>
            {activeImport.status === "awaiting_confirmation" && (
              <button
                type="button"
                disabled={busy}
                onClick={handleConfirm}
                className="rounded-md bg-emerald-700 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-800 disabled:opacity-50"
              >
                Confirm & Commit
              </button>
            )}
          </div>

          <div className="grid grid-cols-2 gap-3 sm:grid-cols-5 text-sm">
            <div className="rounded-lg bg-slate-50 p-3">
              <div className="text-xs text-slate-500">Orders</div>
              <div className="font-semibold">{activeImport.counts.orders ?? 0}</div>
            </div>
            <div className="rounded-lg bg-slate-50 p-3">
              <div className="text-xs text-slate-500">Order Items</div>
              <div className="font-semibold">{activeImport.counts.order_items ?? 0}</div>
            </div>
            <div className="rounded-lg bg-slate-50 p-3">
              <div className="text-xs text-slate-500">Products</div>
              <div className="font-semibold">{activeImport.counts.products ?? 0}</div>
            </div>
            <div className="rounded-lg bg-slate-50 p-3">
              <div className="text-xs text-slate-500">Refunds</div>
              <div className="font-semibold">{activeImport.counts.refunds ?? 0}</div>
            </div>
            <div className="rounded-lg bg-slate-50 p-3">
              <div className="text-xs text-slate-500">Errors</div>
              <div className="font-semibold text-red-700">{activeImport.counts.errors ?? 0}</div>
            </div>
          </div>

          {validationErrors.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-200 text-slate-500">
                  <tr>
                    <th className="py-2 pr-4">File</th>
                    <th className="py-2 pr-4">Row</th>
                    <th className="py-2 pr-4">Code</th>
                    <th className="py-2 pr-4">Field</th>
                    <th className="py-2">Message</th>
                  </tr>
                </thead>
                <tbody>
                  {validationErrors.map((err, i) => (
                    <tr key={i} className="border-b border-slate-100 text-red-800">
                      <td className="py-2 pr-4">{err.file}</td>
                      <td className="py-2 pr-4">{err.row}</td>
                      <td className="py-2 pr-4 font-mono">{err.code}</td>
                      <td className="py-2 pr-4">{err.field}</td>
                      <td className="py-2">{err.message}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-3">
        <h2 className="font-semibold text-slate-900">Import History</h2>
        {history.length === 0 ? (
          <p className="text-sm text-slate-500">No imports yet for this store.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 text-xs text-slate-500">
                <tr>
                  <th className="py-2 pr-4">Created</th>
                  <th className="py-2 pr-4">Status</th>
                  <th className="py-2 pr-4">Data Version</th>
                  <th className="py-2">Orders / Items</th>
                </tr>
              </thead>
              <tbody>
                {history.map((imp) => (
                  <tr key={imp.id} className="border-b border-slate-100">
                    <td className="py-2 pr-4 text-xs text-slate-600">
                      {new Date(imp.created_at).toLocaleString()}
                    </td>
                    <td className="py-2 pr-4 font-medium">{imp.status}</td>
                    <td className="py-2 pr-4">v{imp.data_version}</td>
                    <td className="py-2 text-xs text-slate-600">
                      {imp.counts.orders ?? 0} orders / {imp.counts.order_items ?? 0} items
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
