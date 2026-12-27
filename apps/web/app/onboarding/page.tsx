"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { apiRequest, type Store, type Workspace } from "@/lib/api";
import { getSupabaseClient } from "@/lib/supabase";

const TIMEZONES = ["Asia/Kolkata", "UTC", "America/New_York", "Europe/London", "Asia/Singapore"];
const CURRENCIES = ["INR", "USD", "EUR", "GBP", "SGD"];

export default function OnboardingPage() {
  const supabase = getSupabaseClient();
  const [token, setToken] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [authStatus, setAuthStatus] = useState<string | null>(null);

  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [workspaceName, setWorkspaceName] = useState("My Merchant Store");
  const [selectedWorkspaceId, setSelectedWorkspaceId] = useState("");

  const [storeName, setStoreName] = useState("Primary Store");
  const [currency, setCurrency] = useState("INR");
  const [timezone, setTimezone] = useState("Asia/Kolkata");
  const [createdStore, setCreatedStore] = useState<Store | null>(null);

  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const savedToken = window.localStorage.getItem("insightos_token");
    if (savedToken) {
      setToken(savedToken);
    }
    if (supabase) {
      supabase.auth.getSession().then(({ data }) => {
        if (data.session?.access_token) {
          setToken(data.session.access_token);
          window.localStorage.setItem("insightos_token", data.session.access_token);
        }
      });
    }
  }, [supabase]);

  useEffect(() => {
    if (!token) return;
    apiRequest<Workspace[]>("/workspaces", token)
      .then((ws) => {
        setWorkspaces(ws);
        if (ws.length > 0 && !selectedWorkspaceId) {
          setSelectedWorkspaceId(ws[0].id);
        }
      })
      .catch(() => {
        // token may be expired or API offline
      });
  }, [token, selectedWorkspaceId]);

  async function handleSupabaseAuth(mode: "signin" | "signup") {
    if (!supabase) {
      setError("Supabase env vars are not configured. Paste a dev JWT below.");
      return;
    }
    setError(null);
    setBusy(true);
    try {
      const res =
        mode === "signin"
          ? await supabase.auth.signInWithPassword({ email, password })
          : await supabase.auth.signUp({ email, password });
      if (res.error) throw res.error;
      const accessToken = res.data.session?.access_token;
      if (accessToken) {
        setToken(accessToken);
        window.localStorage.setItem("insightos_token", accessToken);
        setAuthStatus("Signed in with Supabase.");
      } else {
        setAuthStatus("Check your email to confirm your Supabase account.");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed.");
    } finally {
      setBusy(false);
    }
  }

  function handleSaveManualToken() {
    window.localStorage.setItem("insightos_token", token.trim());
    setAuthStatus("Bearer token saved locally.");
  }

  async function handleCreateWorkspace(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const ws = await apiRequest<Workspace>("/workspaces", token, {
        method: "POST",
        body: JSON.stringify({ name: workspaceName }),
      });
      setWorkspaces((prev) => [ws, ...prev]);
      setSelectedWorkspaceId(ws.id);
      setStatusMessage(`Workspace "${ws.name}" created.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create workspace.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCreateStore(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedWorkspaceId) {
      setError("Create or select a workspace first.");
      return;
    }
    setError(null);
    setBusy(true);
    try {
      const store = await apiRequest<Store>("/stores", token, {
        method: "POST",
        body: JSON.stringify({
          workspace_id: selectedWorkspaceId,
          name: storeName,
          currency,
          timezone,
        }),
      });
      setCreatedStore(store);
      window.localStorage.setItem("insightos_store_id", store.id);
      setStatusMessage(`Store "${store.name}" (${store.currency}, ${store.timezone}) created.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create store.");
    } finally {
      setBusy(false);
    }
  }

  async function handleLoadDemo() {
    const storeId = createdStore?.id ?? window.localStorage.getItem("insightos_store_id");
    if (!storeId) {
      setError("Create a store (INR) first before loading the demo dataset.");
      return;
    }
    setError(null);
    setBusy(true);
    try {
      const imp = await apiRequest<{ id: string; data_version: number }>(
        `/stores/${storeId}/demo-import`,
        token,
        { method: "POST" }
      );
      setStatusMessage(`Demo dataset loaded (data_version ${imp.data_version}).`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load demo dataset.");
    } finally {
      setBusy(false);
    }
  }

  const showDevTokenInput =
    process.env.NODE_ENV !== "production" ||
    process.env.NEXT_PUBLIC_ALLOW_DEV_TOKEN === "true";

  return (
    <div className="space-y-8">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Onboarding & Store Setup</h1>
        <p className="mt-1 text-sm text-slate-600">
          Authenticate with Supabase, create a workspace and store, and optionally load the verified
          mini-store fixture.
        </p>
      </div>

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          {error}
        </div>
      )}
      {statusMessage && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
          {statusMessage}
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        {/* 1. Authentication */}
        <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
          <h2 className="font-semibold text-slate-900">1. Authenticate (Supabase Auth)</h2>
          {supabase ? (
            <div className="space-y-3">
              <input
                type="email"
                placeholder="Email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
              />
              <input
                type="password"
                placeholder="Password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
              />
              <div className="flex gap-2">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => handleSupabaseAuth("signin")}
                  className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
                >
                  Sign In
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => handleSupabaseAuth("signup")}
                  className="rounded-md border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
                >
                  Sign Up
                </button>
              </div>
            </div>
          ) : (
            <p className="text-xs text-amber-700">
              Supabase URL/Anon Key not set in `.env.local`. You can paste a Bearer JWT below for
              local testing.
            </p>
          )}

          {showDevTokenInput && (
            <div className="space-y-2 border-t border-slate-100 pt-3">
              <label className="block text-xs font-medium text-slate-600">
                Active Bearer Token (dev only)
              </label>
              <div className="flex gap-2">
                <input
                  type="password"
                  value={token}
                  onChange={(e) => setToken(e.target.value)}
                  placeholder="Paste Supabase JWT"
                  className="w-full rounded-md border border-slate-300 px-3 py-1.5 text-xs"
                />
                <button
                  type="button"
                  onClick={handleSaveManualToken}
                  className="rounded-md border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  Save
                </button>
              </div>
              {authStatus && <p className="text-xs text-emerald-700">{authStatus}</p>}
            </div>
          )}
        </section>

        {/* 2. Workspace */}
        <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
          <h2 className="font-semibold text-slate-900">2. Create or Select Workspace</h2>
          <form onSubmit={handleCreateWorkspace} className="flex gap-2">
            <input
              type="text"
              required
              value={workspaceName}
              onChange={(e) => setWorkspaceName(e.target.value)}
              className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
              placeholder="Workspace name"
            />
            <button
              type="submit"
              disabled={!token || busy}
              className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
            >
              Create
            </button>
          </form>

          {workspaces.length > 0 && (
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">
                Active Workspace
              </label>
              <select
                value={selectedWorkspaceId}
                onChange={(e) => setSelectedWorkspaceId(e.target.value)}
                className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
              >
                {workspaces.map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.name} ({w.role})
                  </option>
                ))}
              </select>
            </div>
          )}
        </section>

        {/* 3. Store */}
        <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
          <h2 className="font-semibold text-slate-900">3. Create Store</h2>
          <form onSubmit={handleCreateStore} className="space-y-3">
            <input
              type="text"
              required
              value={storeName}
              onChange={(e) => setStoreName(e.target.value)}
              className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
              placeholder="Store name"
            />
            <div className="grid grid-cols-2 gap-3">
              <select
                value={currency}
                onChange={(e) => setCurrency(e.target.value)}
                className="rounded-md border border-slate-300 px-3 py-2 text-sm"
              >
                {CURRENCIES.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
              <select
                value={timezone}
                onChange={(e) => setTimezone(e.target.value)}
                className="rounded-md border border-slate-300 px-3 py-2 text-sm"
              >
                {TIMEZONES.map((tz) => (
                  <option key={tz} value={tz}>
                    {tz}
                  </option>
                ))}
              </select>
            </div>
            <button
              type="submit"
              disabled={!token || !selectedWorkspaceId || busy}
              className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
            >
              Create Store
            </button>
          </form>
        </section>

        {/* 4. Demo Dataset */}
        <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
          <h2 className="font-semibold text-slate-900">4. Quickstart Demo or Upload CSV</h2>
          <p className="text-sm text-slate-600">
            Load the hand-verified <code>mini_store</code> fixture (INR, 4 orders including 1
            cancellation and 1 partial refund) or upload your own CSV files.
          </p>
          <div className="flex flex-wrap gap-3">
            <button
              type="button"
              disabled={!token || busy}
              onClick={handleLoadDemo}
              className="rounded-md bg-emerald-700 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-800 disabled:opacity-50"
            >
              Load Mini Store Demo
            </button>
            <Link
              href="/data"
              className="rounded-md border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              Go to CSV Upload →
            </Link>
          </div>
        </section>
      </div>
    </div>
  );
}
