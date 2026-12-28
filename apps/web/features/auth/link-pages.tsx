"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Notice, SweepButton, TextField } from "@/components/ui";
import { requestPasswordReset, resetPassword, tokenFromLink, verifyEmail } from "@/lib/auth";
import { useAction } from "@/lib/use-action";

const LINK = "font-semibold text-ink underline decoration-signal decoration-2 underline-offset-4 hover:text-signal";

function Title({ lines }: { lines: [string, string] }) {
  return (
    <h1 className="headline text-[52px] sm:text-[68px]">
      {lines[0]}
      <br />
      {lines[1]}
    </h1>
  );
}

export function ForgotPasswordForm() {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const { busy, error, run } = useAction();

  return (
    <div className="anim-rise w-full max-w-[400px]">
      <Title lines={["Forgot your", "password?"]} />
      {sent ? (
        <div className="mt-9 space-y-5">
          <Notice tone="success">
            If an account uses {email}, a reset link is on its way. It works once, for 1 hour. Check
            your spam folder if it doesn&rsquo;t arrive in a few minutes.
          </Notice>
        </div>
      ) : (
        <form
          className="mt-9 space-y-5"
          onSubmit={(e) => {
            e.preventDefault();
            run(async () => {
              await requestPasswordReset(email);
              setSent(true);
            });
          }}
        >
          <p className="text-[16px] text-smoke">Enter your account&rsquo;s email and we&rsquo;ll send you a link to choose a new password.</p>
          <TextField id="email" label="Email" type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} />
          {error && <Notice tone="error">{error}</Notice>}
          <SweepButton type="submit" disabled={busy} className="w-full">
            {busy ? "One moment" : "Send reset link"}
          </SweepButton>
        </form>
      )}
      <p className="mt-6 text-[15px] text-smoke">
        Remembered it?{" "}
        <Link href="/login" className={LINK}>
          Log in
        </Link>
      </p>
    </div>
  );
}

export function ResetPasswordForm() {
  const router = useRouter();
  const [token, setToken] = useState<string | null>(null);
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const { busy, error, setError, run } = useAction();

  useEffect(() => {
    setToken(tokenFromLink());
    // Drop the token from the address bar and history once read.
    window.history.replaceState(null, "", window.location.pathname);
  }, []);

  if (token === "") {
    return (
      <div className="anim-rise w-full max-w-[400px] space-y-6">
        <Title lines={["Link not", "complete"]} />
        <Notice tone="error">This reset link is missing its code. Open the link from the email again, or ask for a new one.</Notice>
        <Link href="/forgot-password" className={LINK}>
          Send a new reset link
        </Link>
      </div>
    );
  }

  return (
    <div className="anim-rise w-full max-w-[400px]">
      <Title lines={["Choose a new", "password"]} />
      <form
        className="mt-9 space-y-5"
        onSubmit={(e) => {
          e.preventDefault();
          if (password !== confirm) {
            setError("The two passwords don't match.");
            return;
          }
          run(async () => {
            await resetPassword(token ?? "", password);
            router.push("/dashboard");
          });
        }}
      >
        <TextField id="password" label="New password (8 characters or more)" type="password" required minLength={8} maxLength={128} autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
        <TextField id="confirm" label="Type it again" type="password" required autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
        {error && (
          <Notice tone="error">
            {error}{" "}
            {error.includes("expired") && (
              <Link href="/forgot-password" className={LINK}>
                Send a new link
              </Link>
            )}
          </Notice>
        )}
        <SweepButton type="submit" disabled={busy || token === null} className="w-full">
          {busy ? "One moment" : "Save and log in"}
        </SweepButton>
        <p className="text-[14px] text-smoke">This signs you out on every other device.</p>
      </form>
    </div>
  );
}

export function VerifyEmail() {
  const [state, setState] = useState<"checking" | "done" | "failed">("checking");
  const [message, setMessage] = useState("");

  useEffect(() => {
    const token = tokenFromLink();
    window.history.replaceState(null, "", window.location.pathname);
    if (!token) {
      setState("failed");
      setMessage("This link is missing its code. Open the link from the email again.");
      return;
    }
    verifyEmail(token)
      .then(() => setState("done"))
      .catch((err: unknown) => {
        setState("failed");
        setMessage(err instanceof Error ? err.message : "This link didn't work.");
      });
  }, []);

  return (
    <div className="anim-rise w-full max-w-[400px] space-y-6">
      <Title lines={state === "done" ? ["Email", "confirmed"] : ["Confirming", "your email"]} />
      {state === "checking" && <Notice tone="info">One moment&hellip;</Notice>}
      {state === "done" && <Notice tone="success">Thanks. You can now reset your password by email if you ever forget it.</Notice>}
      {state === "failed" && <Notice tone="error">{message}</Notice>}
      <Link href="/dashboard" className={LINK}>
        Go to your dashboard
      </Link>
    </div>
  );
}
