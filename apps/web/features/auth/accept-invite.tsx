"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Notice, SweepButton } from "@/components/ui";
import { apiRequest, type Workspace } from "@/lib/api";
import { pendingInvite, tokenFromLink } from "@/lib/auth";
import { saveStoreId, useSession } from "@/lib/session";
import { useAction } from "@/lib/use-action";

const LINK = "font-semibold text-ink underline decoration-signal decoration-2 underline-offset-4 hover:text-signal";

interface Accepted {
  workspace: Workspace;
  store_id: string | null;
}

/** Opens an emailed invitation. Signed out: remember it for this tab and send the person to
    log in or sign up (they come back here). Signed in: accept and open the workspace. */
export function AcceptInvite() {
  const router = useRouter();
  const { token, ready } = useSession();
  const [invite, setInvite] = useState("");
  const { busy, error, run } = useAction();

  useEffect(() => {
    const fromLink = tokenFromLink();
    if (fromLink) {
      pendingInvite.save(fromLink);
      window.history.replaceState(null, "", window.location.pathname); // drop the token from the address bar
    }
    setInvite(fromLink || pendingInvite.read());
  }, []);

  const accept = () =>
    run(async () => {
      const result = await apiRequest<Accepted>("/invitations/accept", token, {
        method: "POST",
        body: JSON.stringify({ token: invite }),
      });
      pendingInvite.clear();
      saveStoreId(result.store_id);
      router.push(result.store_id ? "/dashboard" : "/onboarding");
    });

  return (
    <div className="anim-rise w-full max-w-[400px]">
      <h1 className="headline text-[52px] sm:text-[68px]">
        Join the
        <br />
        team
      </h1>
      <div className="mt-9 space-y-5">
        {!invite ? (
          <Notice tone="error">This invitation link is incomplete. Open the link from your email again.</Notice>
        ) : !ready ? null : !token ? (
          <>
            <p className="text-[16px] text-smoke">
              You&rsquo;ve been invited to an InsightOS workspace. Log in, or sign up with the email
              address the invitation was sent to, and you&rsquo;ll come back here to accept it.
            </p>
            <p className="flex gap-6 text-[16px]">
              <Link href="/login" className={LINK}>
                Log in
              </Link>
              <Link href="/signup" className={LINK}>
                Sign up
              </Link>
            </p>
          </>
        ) : (
          <>
            <p className="text-[16px] text-smoke">Accept the invitation to see the workspace&rsquo;s stores.</p>
            {error && <Notice tone="error">{error}</Notice>}
            <SweepButton type="button" disabled={busy} onClick={accept} className="w-full">
              {busy ? "One moment" : "Accept invitation"}
            </SweepButton>
          </>
        )}
      </div>
    </div>
  );
}
