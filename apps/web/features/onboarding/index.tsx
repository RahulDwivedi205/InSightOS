"use client";

import { useState, type ReactNode } from "react";
import Link from "next/link";
import { Check } from "lucide-react";
import { ShopArt } from "@/components/graphics/illustrations";
import { Notice, PageHeader, SelectField, SweepButton, TextField } from "@/components/ui";
import { DevTokenForm } from "@/features/auth/dev-token-form";
import { useSignIn } from "@/features/auth/use-sign-in";
import { CURRENCIES, TIMEZONES } from "@/lib/options";
import { supabaseConfigured } from "@/lib/session";
import { SetupReceipt } from "./setup-receipt";
import { useOnboarding } from "./use-onboarding";

function Step({ n, title, hint, done, children }: { n: number; title: string; hint: string; done: boolean; children: ReactNode }) {
  return (
    <li className="grid gap-x-8 gap-y-5 border-line py-8 not-first:border-t sm:grid-cols-[64px_1fr]">
      <span className={`figure text-[64px] ${done ? "text-moss" : "text-ink"}`}>
        {done ? <Check className="h-14 w-14" strokeWidth={2.6} aria-label="Done" /> : n}
      </span>
      <div className="min-w-0">
        <h2 className="title text-[24px]">{title}</h2>
        <p className="mt-1 mb-5 text-[15px] text-smoke">{hint}</p>
        {children}
      </div>
    </li>
  );
}

function SignInStep() {
  const { submit, busy, error, status } = useSignIn();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  return (
    <div className="space-y-4">
      {supabaseConfigured ? (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            submit("signin", email, password);
          }}
          className="space-y-4"
        >
          <div className="grid gap-4 sm:grid-cols-2">
            <TextField id="email" label="Email" type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} />
            <TextField id="password" label="Password" type="password" required autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
          </div>
          <div className="flex gap-2">
            <button type="submit" disabled={busy} className="btn btn-dark">
              Sign In
            </button>
            <button type="button" disabled={busy || !email || !password} onClick={() => submit("signup", email, password)} className="btn btn-line">
              Sign Up
            </button>
          </div>
        </form>
      ) : (
        <Notice tone="warning">
          Supabase URL/Anon Key not set in <code className="font-mono">.env.local</code>. You can
          paste a Bearer JWT below for local testing.
        </Notice>
      )}
      {error && <Notice tone="error">{error}</Notice>}
      {status && <p role="status" className="text-[14px] font-medium text-moss">{status}</p>}
      <DevTokenForm />
    </div>
  );
}

export function Onboarding() {
  const o = useOnboarding();
  const [workspaceName, setWorkspaceName] = useState("My Merchant Store");
  const [storeName, setStoreName] = useState("Primary Store");
  const [currency, setCurrency] = useState("INR");
  const [timezone, setTimezone] = useState("Asia/Kolkata");

  return (
    <>
      <PageHeader copy="white" title={<>Store<br />setup</>} art={<ShopArt open={Boolean(o.store)} />}>
        Sign in, create a workspace and a store, then load the demo or your own files.
      </PageHeader>
      {o.error && <Notice tone="error">{o.error}</Notice>}
      {o.message && <Notice tone="success">{o.message}</Notice>}

      <div className="grid items-start gap-6 lg:grid-cols-[1fr_310px]">
        <ol className="rounded-panel bg-white px-5 sm:px-8">
          <Step n={1} title="Sign in" done={o.signedIn} hint={o.signedIn ? "This browser has a saved session." : "With your Supabase account."}>
            <SignInStep />
          </Step>

          <Step n={2} title="Workspace" done={Boolean(o.selected)} hint={o.selected ? `Using ${o.selected.name}.` : "Holds your stores and members."}>
            {o.workspaces.length > 0 && (
              <SelectField
                id="workspace"
                label="Active Workspace"
                className="mb-5"
                value={o.selected?.id ?? ""}
                onChange={(e) => o.pickWorkspace(e.target.value)}
                options={o.workspaces.map((w) => ({ value: w.id, label: `${w.name} (${w.role})` }))}
              />
            )}
            <form
              onSubmit={(e) => {
                e.preventDefault();
                o.createWorkspace(workspaceName);
              }}
              className="flex items-end gap-2"
            >
              <TextField id="workspace-name" label="New workspace name" required className="min-w-0 flex-1" value={workspaceName} onChange={(e) => setWorkspaceName(e.target.value)} />
              <button type="submit" disabled={!o.signedIn || o.busy} className="btn btn-dark">
                Create
              </button>
            </form>
          </Step>

          <Step n={3} title="Store" done={Boolean(o.store)} hint={o.store ? `Using ${o.store.name}, ${o.store.currency}. You can add another.` : "One currency and one reporting timezone."}>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                o.createStore({ name: storeName, currency, timezone });
              }}
              className="grid gap-4 sm:grid-cols-2"
            >
              <TextField id="store-name" label="Store name" required className="sm:col-span-2" value={storeName} onChange={(e) => setStoreName(e.target.value)} />
              <SelectField id="currency" label="Currency" value={currency} onChange={(e) => setCurrency(e.target.value)} options={CURRENCIES} />
              <SelectField id="timezone" label="Timezone" value={timezone} onChange={(e) => setTimezone(e.target.value)} options={TIMEZONES} />
              <button type="submit" disabled={!o.selected || o.busy} className="btn btn-dark justify-self-start">
                Create Store
              </button>
            </form>
          </Step>

          <Step n={4} title="Orders" done={o.hasOrders} hint="Start with four demo orders, or your own CSVs.">
            <p className="mb-5 max-w-[56ch] text-[15px] leading-relaxed text-smoke">
              The mini store demo is in INR and includes one cancellation and one partial refund, so
              you can see how each is counted.
            </p>
            <div className="flex flex-wrap gap-3">
              <SweepButton type="button" disabled={!o.signedIn || o.busy} onClick={o.loadDemo}>
                Load Mini Store Demo
              </SweepButton>
              <Link href="/data" className="btn btn-line h-12">
                Go to CSV Upload
              </Link>
            </div>
          </Step>
        </ol>

        <div className="lg:sticky lg:top-8">
          <SetupReceipt
            complete={o.hasOrders}
            lines={[
              { label: "Session", value: o.signedIn ? "Saved" : null },
              { label: "Workspace", value: o.selected?.name ?? null },
              { label: "Store", value: o.store ? `${o.store.name}, ${o.store.currency}` : null },
              { label: "Orders", value: o.demo ? "Demo loaded" : o.hasOrders ? "Imported" : null },
            ]}
          />
        </div>
      </div>
    </>
  );
}
