"use client";

import { useEffect, useState } from "react";
import { fetchMe, type AuthUser } from "./auth";
import { useSession } from "./session";

/* The signed-in account, fetched once per access token and shared by every component that asks. */
const cache = new Map<string, Promise<AuthUser | null>>();

export function useMe(): AuthUser | null {
  const { token } = useSession();
  const [user, setUser] = useState<AuthUser | null>(null);
  useEffect(() => {
    if (!token) return setUser(null);
    let live = true;
    if (!cache.has(token)) {
      if (cache.size > 4) cache.clear();
      cache.set(token, fetchMe(token).catch(() => null)); // developer tokens have no account
    }
    cache.get(token)!.then((u) => live && setUser(u));
    return () => {
      live = false;
    };
  }, [token]);
  return user;
}

/** True for a live-demo guest: a read-only viewer, so screens hide what they could not save. */
export function useIsGuest(): boolean {
  return Boolean(useMe()?.is_guest);
}

/** The one sentence every read-only screen of the demo shows instead of a write control. */
export const GUEST_READ_ONLY =
  "The live demo is read-only, so this can't be changed here. Create a free account to use your own data.";
