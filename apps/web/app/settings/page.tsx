"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { AlertTriangle, CheckCircle2, Shield, Store as StoreIcon, Trash2 } from "lucide-react";
import { useAppContext } from "@/components/app-context";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorBanner } from "@/components/ui/error-banner";
import { PageHeader } from "@/components/ui/page-header";
import { apiRequest, type ImportRecord, type Store } from "@/lib/api";

const TIMEZONES = ["Asia/Kolkata", "UTC", "America/New_York", "Europe/London", "Asia/Singapore"];

export default function SettingsPage() {
  const { token, storeId, activeStore, setStoreId, refreshActiveStore } = useAppContext();
  const [imports, setImports] = useState<ImportRecord[]>([]);
  const [storeName, setStoreName] = useState("");
  const [timezone, setTimezone] = useState("Asia/Kolkata");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const loadSettings = useCallback(async () => {
    if (!token || !storeId) return;
    setError(null);
    try {
      const [st, impList] = await Promise.all([
        apiRequest<Store>(`/stores/${storeId}`, token),
        apiRequest<ImportRecord[]>(`/stores/${storeId}/imports`, token),
      ]);
      setStoreName(st.name);
      setTimezone(st.timezone);
      setImports(impList);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load store settings.");
    }
  }, [token, storeId]);

  useEffect(() => {
    loadSettings();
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
      await refreshActiveStore(storeId);
      setMessage(`Store settings saved (data version v${updated.data_version}).`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update store settings.");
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
      setMessage("Import removed and daily metrics recomputed.");
      await Promise.all([loadSettings(), refreshActiveStore(storeId)]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete import.");
    }
  }

  async function handleDeleteWorkspace() {
    if (!activeStore) return;
    if (
      !window.confirm(
        "Delete this workspace and immediately revoke access to all its stores?"
      )
    ) {
      return;
    }
    setError(null);
    try {
      await apiRequest(`/workspaces/${activeStore.workspace_id}`, token, {
        method: "DELETE",
      });
      setStoreId("");
      setImports([]);
      setMessage("Workspace deleted.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete workspace.");
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Settings"
        description="Configure store timezone, review retention policies, and manage audited deletions."
        badges={
          activeStore ? (
            <Badge variant="outline">
              {activeStore.currency} • v{activeStore.data_version}
            </Badge>
          ) : null
        }
      />

      {error && <ErrorBanner message={error} onRetry={loadSettings} />}
      {message && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
          <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
          <span>{message}</span>
        </div>
      )}

      {!token || !storeId ? (
        <EmptyState
          icon={StoreIcon}
          title="No store selected"
          description="Authenticate and create a store in Onboarding to configure settings."
          action={
            <Link
              href="/onboarding"
              className="inline-flex h-9 items-center rounded-lg bg-zinc-900 px-4 text-sm font-medium text-white hover:bg-zinc-800"
            >
              Go to Onboarding
            </Link>
          }
        />
      ) : (
        <div className="space-y-5">
          {/* Store Config */}
          <Card>
            <CardHeader>
              <CardTitle>Store Configuration</CardTitle>
              <CardDescription>
                Changing the reporting timezone triggers a metric recomputation.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <form
                onSubmit={handleSaveStore}
                className="grid items-end gap-4 sm:grid-cols-3"
              >
                <div>
                  <label htmlFor="settings-name" className="mb-1 block text-xs font-medium text-zinc-700">
                    Store name
                  </label>
                  <input
                    id="settings-name"
                    type="text"
                    required
                    value={storeName}
                    onChange={(e) => setStoreName(e.target.value)}
                    className="h-9 w-full rounded-lg border border-zinc-200 bg-white px-3 text-sm"
                  />
                </div>
                <div>
                  <label htmlFor="settings-tz" className="mb-1 block text-xs font-medium text-zinc-700">
                    Reporting timezone
                  </label>
                  <select
                    id="settings-tz"
                    value={timezone}
                    onChange={(e) => setTimezone(e.target.value)}
                    className="h-9 w-full rounded-lg border border-zinc-200 bg-white px-3 text-sm"
                  >
                    {TIMEZONES.map((tz) => (
                      <option key={tz} value={tz}>
                        {tz}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <Button type="submit" disabled={busy}>
                    {busy ? "Saving..." : "Save Changes"}
                  </Button>
                </div>
              </form>
            </CardContent>
          </Card>

          {/* Retention */}
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Shield className="h-4 w-4 text-zinc-500" />
                Data Retention Policy
              </CardTitle>
              <CardDescription>Standard retention targets for merchant data isolation.</CardDescription>
            </CardHeader>
            <CardContent>
              <div className="grid gap-3 text-xs sm:grid-cols-2 lg:grid-cols-4">
                {[
                  { label: "Raw CSV uploads", value: "30 days" },
                  { label: "AI Analyst chats", value: "90 days" },
                  { label: "Audit log events", value: "180 days" },
                  { label: "Workspace deletion", value: "≤ 30 days" },
                ].map((item) => (
                  <div
                    key={item.label}
                    className="rounded-lg border border-zinc-200/80 bg-zinc-50/70 p-3"
                  >
                    <div className="text-zinc-500">{item.label}</div>
                    <div className="mt-1 text-sm font-semibold text-zinc-900">{item.value}</div>
                  </div>
                ))}
              </div>
            </CardContent>
          </Card>

          {/* Import Management */}
          <Card>
            <CardHeader>
              <CardTitle>Import Management</CardTitle>
              <CardDescription>
                Removing an import rolls back lineage, recomputes daily metrics, and invalidates
                stale forecasts.
              </CardDescription>
            </CardHeader>
            <CardContent>
              {imports.length === 0 ? (
                <p className="text-sm text-zinc-500">No imports recorded for this store yet.</p>
              ) : (
                <div className="divide-y divide-zinc-100 rounded-lg border border-zinc-200">
                  {imports.map((imp) => (
                    <div
                      key={imp.id}
                      className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-sm"
                    >
                      <div className="flex flex-wrap items-center gap-2.5">
                        <span className="font-mono text-xs text-zinc-600">{imp.id.slice(0, 8)}</span>
                        <Badge
                          variant={
                            imp.status === "succeeded"
                              ? "success"
                              : imp.status === "canceled"
                                ? "outline"
                                : "warning"
                          }
                        >
                          {imp.status}
                        </Badge>
                        <span className="text-xs text-zinc-500">v{imp.data_version}</span>
                      </div>
                      {imp.status !== "canceled" && (
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => handleDeleteImport(imp.id)}
                          className="border-red-200 text-red-700 hover:bg-red-50"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                          Remove
                        </Button>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>

          {/* Danger Zone */}
          {activeStore && (
            <Card className="border-red-200 bg-red-50/40">
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-red-900">
                  <AlertTriangle className="h-4 w-4 text-red-600" />
                  Danger Zone
                </CardTitle>
                <CardDescription className="text-red-800/80">
                  Soft-deleting the workspace immediately revokes access across all API routes.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <Button variant="danger" onClick={handleDeleteWorkspace}>
                  Delete Workspace
                </Button>
              </CardContent>
            </Card>
          )}
        </div>
      )}
    </div>
  );
}
