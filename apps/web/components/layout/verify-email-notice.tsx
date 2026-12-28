"use client";

import { useEffect, useState } from "react";
import { Notice } from "@/components/ui";
import { fetchMe, resendVerification, type AuthUser } from "@/lib/auth";
import { useSession } from "@/lib/session";
import { useAction } from "@/lib/use-action";

/** Asks people to confirm their email, so password reset by email works for them. */
export function VerifyEmailNotice() {
  const { token } = useSession();
  const [user, setUser] = useState<AuthUser | null>(null);
  const [sent, setSent] = useState(false);
  const { busy, error, run } = useAction();

  useEffect(() => {
    if (!token) return setUser(null);
    const controller = new AbortController();
    fetchMe(token, controller.signal)
      .then(setUser)
      .catch(() => setUser(null)); // developer tokens have no account: nothing to confirm
    return () => controller.abort();
  }, [token]);

  if (!user || user.email_verified || !user.email) return null;
  return (
    <Notice
      tone="warning"
      action={
        !sent && (
          <button
            type="button"
            disabled={busy}
            onClick={() => run(async () => {
              await resendVerification(token);
              setSent(true);
            })}
            className="shrink-0 font-semibold underline underline-offset-4"
          >
            {busy ? "Sending" : "Resend email"}
          </button>
        )
      }
    >
      {sent
        ? `Sent. Open the link we emailed to ${user.email}.`
        : error ?? `Confirm your email (${user.email}) so you can reset your password if you forget it.`}
    </Notice>
  );
}
