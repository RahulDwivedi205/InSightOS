"use client";

import { useRouter } from "next/navigation";
import { startGuestDemo } from "@/lib/auth";
import { useAction } from "@/lib/use-action";

/** One click into the synthetic demo store: no sign-up, read-only, two hours. */
export function TryDemoButton({ className = "", children = "Try the live demo" }: {
  className?: string;
  children?: React.ReactNode;
}) {
  const router = useRouter();
  const { busy, error, run } = useAction();
  return (
    <span className="inline-flex flex-col gap-2">
      <button
        type="button"
        disabled={busy}
        onClick={() => run(async () => {
          await startGuestDemo();
          router.push("/dashboard");
        })}
        className={className}
      >
        {busy ? "Opening the demo..." : children}
      </button>
      {error && <span role="alert" className="text-[14px] font-medium text-crimson">{error}</span>}
    </span>
  );
}
