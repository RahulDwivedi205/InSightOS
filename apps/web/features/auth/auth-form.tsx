"use client";

import { useState } from "react";
import Link from "next/link";
import { TryDemoButton } from "@/features/demo/try-demo";
import { useRouter } from "next/navigation";
import { Notice, SweepButton, TextField } from "@/components/ui";
import { pendingInvite } from "@/lib/auth";
import { devTokenAllowed } from "@/lib/session";
import { DevTokenForm } from "./dev-token-form";
import { useSignIn, type AuthMode } from "./use-sign-in";

const TEXT = {
  signin: { title: ["Welcome", "back"], action: "Log in", next: "/dashboard", ask: "New to InsightOS?", other: "Sign up", href: "/signup", password: "current-password" },
  signup: { title: ["Open your", "account"], action: "Sign up", next: "/onboarding", ask: "Already have an account?", other: "Log in", href: "/login", password: "new-password" },
} as const;

export function AuthForm({ mode }: { mode: AuthMode }) {
  const router = useRouter();
  const text = TEXT[mode];
  // Someone who opened an invitation before signing in goes back to accept it.
  const goOn = () => router.push(pendingInvite.read() ? "/invite" : text.next);
  const { submit, busy, error, status } = useSignIn(goOn);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");

  return (
    <div className="anim-rise w-full max-w-[400px]">
      <h1 className="headline text-[52px] sm:text-[68px]">
        {text.title[0]}
        <br />
        {text.title[1]}
      </h1>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          submit(mode, email, password);
        }}
        className="mt-9 space-y-5"
      >
        <TextField id="email" label="Email" type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} />
        <TextField id="password" label="Password" type="password" required autoComplete={text.password} value={password} onChange={(e) => setPassword(e.target.value)} />
        {mode === "signin" && (
          <p className="-mt-2 text-right text-[14px]">
            <Link href="/forgot-password" className="font-medium text-smoke underline underline-offset-4 hover:text-ink">
              Forgot password?
            </Link>
          </p>
        )}
        {error && <Notice tone="error">{error}</Notice>}
        {status && <Notice tone="success">{status}</Notice>}
        <SweepButton type="submit" disabled={busy} className="w-full">
          {busy ? "One moment" : text.action}
        </SweepButton>
      </form>
      <p className="mt-6 text-[15px] text-smoke">
        {text.ask}{" "}
        <Link href={text.href} className="font-semibold text-ink underline decoration-signal decoration-2 underline-offset-4 hover:text-signal">
          {text.other}
        </Link>
      </p>
      <p className="mt-3 text-[15px] text-smoke">
        Just looking?{" "}
        <TryDemoButton className="font-semibold text-ink underline decoration-signal decoration-2 underline-offset-4 hover:text-signal">
          Try the live demo
        </TryDemoButton>
      </p>
      {devTokenAllowed && (
        <details className="mt-8 border-t border-line pt-5">
          <summary className="text-[14px] font-medium text-smoke hover:text-ink">Use a developer token</summary>
          <div className="mt-4">
            <DevTokenForm onSaved={goOn} />
          </div>
        </details>
      )}
    </div>
  );
}
