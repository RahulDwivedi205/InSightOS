"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, CheckCircle2, KeyRound, Layers, Sparkles, Store as StoreIcon } from "lucide-react";
import { useAppContext } from "@/components/app-context";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorBanner } from "@/components/ui/error-banner";
import { PageHeader } from "@/components/ui/page-header";
import { apiRequest, type Store, type Workspace } from "@/lib/api";
import { getSupabaseClient } from "@/lib/supabase";

const TIMEZONES = ["Asia/Kolkata", "UTC", "America/New_York", "Europe/London", "Asia/Singapore"];
const CURRENCIES = ["INR", "USD", "EUR", "GBP", "SGD"];

export default function OnboardingPage() {
  const supabase = getSupabaseClient();
  const {
    token,
    userEmail,
    workspaces,
    activeStore,
    storeId,
    setToken,
    setStoreId,
    refreshWorkspaces,
    refreshActiveStore,
  } = useAppContext();

  const [manualToken, setManualToken] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [authMessage, setAuthMessage] = useState<string | null>(null);

  const [workspaceName, setWorkspaceName] = useState("My Merchant Workspace");
  const [selectedWorkspaceId, setSelectedWorkspaceId] = useState("");

  const [storeName, setStoreName] = useState("Primary Store");
  const [currency, setCurrency] = useState("INR");
  const [timezone, setTimezone] = useState("Asia/Kolkata");

  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setManualToken(token);
  }, [token]);

  useEffect(() => {
    if (workspaces.length > 0 && !selectedWorkspaceId) {
      setSelectedWorkspaceId(workspaces[0].id);
    }
  }, [workspaces, selectedWorkspaceId]);

  const showDevTokenInput =
    process.env.NODE_ENV !== "production" ||
    process.env.NEXT_PUBLIC_ALLOW_DEV_TOKEN === "true";

  async function handleSupabaseAuth(mode: "signin" | "signup") {
    if (!supabase) {
      setError("Supabase environment variables are not configured. Use a dev JWT below.");
      return;
    }
    setError(null);
    setAuthMessage(null);
    setBusy(true);
    try {
      const res =
        mode === "signin"
          ? await supabase.auth.signInWithPassword({ email, password })
          : await supabase.auth.signUp({ email, password });
      if (res.error) throw res.error;
      const accessToken = res.data.session?.access_token;
      if (accessToken) {
        setToken(accessToken, res.data.user?.email ?? email);
        await refreshWorkspaces(accessToken);
        setAuthMessage("Signed in successfully.");
      } else {
        setAuthMessage("Check your inbox to confirm your email address.");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveManualToken() {
    setError(null);
    const trimmed = manualToken.trim();
    setToken(trimmed, null);
    if (trimmed) {
      await refreshWorkspaces(trimmed);
      setAuthMessage("Bearer token saved locally.");
    }
  }

  async function handleCreateWorkspace(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setStatusMessage(null);
    setBusy(true);
    try {
      const ws = await apiRequest<Workspace>("/workspaces", token, {
        method: "POST",
        body: JSON.stringify({ name: workspaceName }),
      });
      await refreshWorkspaces();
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
    setStatusMessage(null);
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
      setStoreId(store.id);
      await refreshActiveStore(store.id);
      setStatusMessage(`Store "${store.name}" (${store.currency}, ${store.timezone}) created.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create store.");
    } finally {
      setBusy(false);
    }
  }

  async function handleLoadDemo() {
    if (!storeId) {
      setError("Create an INR store first before loading the demo dataset.");
      return;
    }
    setError(null);
    setStatusMessage(null);
    setBusy(true);
    try {
      const imp = await apiRequest<{ id: string; data_version: number }>(
        `/stores/${storeId}/demo-import`,
        token,
        { method: "POST" }
      );
      await refreshActiveStore(storeId);
      setStatusMessage(`Demo dataset loaded (data version v${imp.data_version}).`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load demo dataset.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Onboarding & Store Setup"
        description="Authenticate, create your workspace and store, then load the verified fixture or upload CSVs."
        badges={
          activeStore ? (
            <Badge variant="success">
              <CheckCircle2 className="h-3 w-3" />
              {activeStore.name} ({activeStore.currency})
            </Badge>
          ) : null
        }
      />

      {error && <ErrorBanner message={error} />}
      {statusMessage && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
          <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
          <span>{statusMessage}</span>
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-2">
        {/* Step 1: Auth */}
        <Card>
          <CardHeader>
            <div className="flex items-center justify-between">
              <CardTitle className="flex items-center gap-2">
                <KeyRound className="h-4 w-4 text-zinc-500" />
                1. Authentication
              </CardTitle>
              <Badge variant={token ? "success" : "outline"}>
                {token ? (userEmail ? "Signed in" : "Token active") : "Required"}
              </Badge>
            </div>
            <CardDescription>Sign in with Supabase Auth to establish a tenant-scoped session.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {supabase ? (
              <div className="space-y-3">
                <div>
                  <label htmlFor="auth-email" className="mb-1 block text-xs font-medium text-zinc-700">
                    Email
                  </label>
                  <input
                    id="auth-email"
                    type="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="merchant@company.com"
                    className="h-9 w-full rounded-lg border border-zinc-200 bg-white px-3 text-sm"
                  />
                </div>
                <div>
                  <label htmlFor="auth-password" className="mb-1 block text-xs font-medium text-zinc-700">
                    Password
                  </label>
                  <input
                    id="auth-password"
                    type="password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="••••••••"
                    className="h-9 w-full rounded-lg border border-zinc-200 bg-white px-3 text-sm"
                  />
                </div>
                <div className="flex gap-2 pt-1">
                  <Button disabled={busy} onClick={() => handleSupabaseAuth("signin")}>
                    Sign In
                  </Button>
                  <Button
                    variant="outline"
                    disabled={busy}
                    onClick={() => handleSupabaseAuth("signup")}
                  >
                    Create Account
                  </Button>
                </div>
              </div>
            ) : (
              <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
                Supabase env vars are not set in <code>apps/web/.env.local</code>.
              </p>
            )}

            {showDevTokenInput && (
              <div className="space-y-2 border-t border-zinc-100 pt-3">
                <label htmlFor="dev-jwt" className="block text-xs font-medium text-zinc-600">
                  Bearer Token (development only)
                </label>
                <div className="flex gap-2">
                  <input
                    id="dev-jwt"
                    type="password"
                    value={manualToken}
                    onChange={(e) => setManualToken(e.target.value)}
                    placeholder="Paste Supabase JWT"
                    className="h-8 w-full rounded-lg border border-zinc-200 bg-white px-3 text-xs font-mono"
                  />
                  <Button variant="outline" size="sm" onClick={handleSaveManualToken}>
                    Save
                  </Button>
                </div>
              </div>
            )}

            {authMessage && <p className="text-xs font-medium text-emerald-700">{authMessage}</p>}
          </CardContent>
        </Card>

        {/* Step 2: Workspace */}
        <Card>
          <CardHeader>
            <div className="flex items-center justify-between">
              <CardTitle className="flex items-center gap-2">
                <Layers className="h-4 w-4 text-zinc-500" />
                2. Workspace
              </CardTitle>
              <Badge variant={workspaces.length > 0 ? "success" : "outline"}>
                {workspaces.length} found
              </Badge>
            </div>
            <CardDescription>Workspaces isolate data, users, jobs, and chat history.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <form onSubmit={handleCreateWorkspace} className="space-y-2">
              <label htmlFor="ws-name" className="block text-xs font-medium text-zinc-700">
                New workspace name
              </label>
              <div className="flex gap-2">
                <input
                  id="ws-name"
                  type="text"
                  required
                  value={workspaceName}
                  onChange={(e) => setWorkspaceName(e.target.value)}
                  className="h-9 w-full rounded-lg border border-zinc-200 bg-white px-3 text-sm"
                />
                <Button type="submit" disabled={!token || busy}>
                  Create
                </Button>
              </div>
            </form>

            {workspaces.length > 0 && (
              <div>
                <label htmlFor="ws-select" className="mb-1 block text-xs font-medium text-zinc-700">
                  Select active workspace
                </label>
                <select
                  id="ws-select"
                  value={selectedWorkspaceId}
                  onChange={(e) => setSelectedWorkspaceId(e.target.value)}
                  className="h-9 w-full rounded-lg border border-zinc-200 bg-white px-3 text-sm"
                >
                  {workspaces.map((w) => (
                    <option key={w.id} value={w.id}>
                      {w.name} ({w.role})
                    </option>
                  ))}
                </select>
              </div>
            )}
          </CardContent>
        </Card>

        {/* Step 3: Store */}
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <StoreIcon className="h-4 w-4 text-zinc-500" />
              3. Store Configuration
            </CardTitle>
            <CardDescription>Single currency and IANA reporting timezone per store.</CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleCreateStore} className="space-y-3">
              <div>
                <label htmlFor="store-name" className="mb-1 block text-xs font-medium text-zinc-700">
                  Store name
                </label>
                <input
                  id="store-name"
                  type="text"
                  required
                  value={storeName}
                  onChange={(e) => setStoreName(e.target.value)}
                  className="h-9 w-full rounded-lg border border-zinc-200 bg-white px-3 text-sm"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label htmlFor="store-curr" className="mb-1 block text-xs font-medium text-zinc-700">
                    Currency
                  </label>
                  <select
                    id="store-curr"
                    value={currency}
                    onChange={(e) => setCurrency(e.target.value)}
                    className="h-9 w-full rounded-lg border border-zinc-200 bg-white px-3 text-sm"
                  >
                    {CURRENCIES.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label htmlFor="store-tz" className="mb-1 block text-xs font-medium text-zinc-700">
                    Timezone
                  </label>
                  <select
                    id="store-tz"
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
              </div>
              <Button
                type="submit"
                disabled={!token || !selectedWorkspaceId || busy}
                className="mt-1"
              >
                Create Store
              </Button>
            </form>
          </CardContent>
        </Card>

        {/* Step 4: Data */}
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-emerald-600" />
              4. Load Data
            </CardTitle>
            <CardDescription>
              Load the verified <code>mini_store</code> fixture (INR, 4 orders including 1
              cancellation and 1 partial refund) or upload your own CSV files.
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-3">
            <Button variant="brand" disabled={!token || !storeId || busy} onClick={handleLoadDemo}>
              Load Verified Demo Dataset
            </Button>
            <Link
              href="/data"
              className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-zinc-200 bg-white px-3.5 text-sm font-medium text-zinc-800 hover:bg-zinc-50"
            >
              Upload CSVs
              <ArrowRight className="h-3.5 w-3.5" />
            </Link>
            <Link
              href="/dashboard"
              className="inline-flex h-9 items-center gap-1.5 rounded-lg px-3.5 text-sm font-medium text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900"
            >
              View Dashboard
            </Link>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
