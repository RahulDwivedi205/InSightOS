"use client";

import { useRouter } from "next/navigation";
import { Notice } from "@/components/ui";
import { logOut, startGuestDemo } from "@/lib/auth";
import { useAction } from "@/lib/use-action";
import { useMe } from "@/lib/use-me";

/** Shown on every screen of a guest visit: the data is synthetic and the visit is read-only. */
export function DemoNotice() {
  const router = useRouter();
  const user = useMe();
  const { busy, error, run } = useAction();

  if (!user?.is_guest) return null;
  const ends = user.guest_expires_at
    ? new Date(user.guest_expires_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
    : null;
  return (
    <Notice
      tone="info"
      action={
        <span className="flex shrink-0 gap-4">
          <button
            type="button"
            disabled={busy}
            onClick={() => run(async () => {
              await logOut();
              await startGuestDemo();
              router.refresh();
            })}
            className="font-semibold underline underline-offset-4"
          >
            Start again
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => run(async () => {
              await logOut();
              router.push("/");
            })}
            className="font-semibold underline underline-offset-4"
          >
            Exit demo
          </button>
        </span>
      }
    >
      {error ?? (
        <>
          <strong className="font-semibold">Live demo with synthetic data.</strong> Kestrel Living is a generated
          store, not a real business. You can look at everything but change nothing
          {ends ? `; this visit ends at ${ends}` : ""}. The analyst uses the free rule-based engine.
        </>
      )}
    </Notice>
  );
}
