"use client";

import type { ReactNode } from "react";
import { ShopArt } from "@/components/graphics/illustrations";
import { Empty, SweepLink } from "@/components/ui";
import { useSession } from "@/lib/session";

/** Shown on data screens when this browser has no saved session or store yet. */
export function ConnectNotice({ children }: { children: ReactNode }) {
  const { ready, token, storeId } = useSession();
  if (!ready || (token && storeId)) return null;
  return (
    <Empty
      art={<ShopArt open={false} />}
      title="Open your store first"
      action={
        <SweepLink href="/onboarding" tone="dark">
          Set up your store
        </SweepLink>
      }
    >
      {children}
    </Empty>
  );
}
