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
