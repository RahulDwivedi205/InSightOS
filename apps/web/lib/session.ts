"use client";

import { useEffect, useSyncExternalStore } from "react";

/* The browser session: an API token and the store being viewed. All reads and writes go through
   this file, so every screen updates when either one changes. */

const TOKEN_KEY = "insightos_token";
const STORE_KEY = "insightos_store_id";
const CHANGED = "insightos:session";

export interface Session {
  token: string;
  storeId: string;
  /** False on the server and during hydration, when the browser's storage can't be read yet. */
  ready: boolean;
}

function write(key: string, value: string | null) {
  if (value) window.localStorage.setItem(key, value);
  else window.localStorage.removeItem(key);
  window.dispatchEvent(new Event(CHANGED));
}

export const saveToken = (token: string) => write(TOKEN_KEY, token.trim());
export const saveStoreId = (id: string | null) => write(STORE_KEY, id && id.trim());

function subscribe(onChange: () => void) {
  window.addEventListener(CHANGED, onChange);
  window.addEventListener("storage", onChange);
  return () => {
    window.removeEventListener(CHANGED, onChange);
    window.removeEventListener("storage", onChange);
  };
}

const read = (key: string) => () => window.localStorage.getItem(key) ?? "";
const readToken = read(TOKEN_KEY);
const readStoreId = read(STORE_KEY);
const onServer = () => null;

export function useSession(): Session {
  const token = useSyncExternalStore<string | null>(subscribe, readToken, onServer);
  const storeId = useSyncExternalStore<string | null>(subscribe, readStoreId, onServer);
  return { token: token ?? "", storeId: storeId ?? "", ready: token !== null };
}

export const supabaseConfigured = Boolean(
  process.env.NEXT_PUBLIC_SUPABASE_URL && process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY
);

/** Loaded on demand, so pages that never sign anyone in don't carry the library. */
export async function loadSupabase() {
  const client = (await import("./supabase")).getSupabaseClient();
  if (!client) throw new Error("Sign-in isn't set up here yet: the Supabase URL and key are missing.");
  return client;
}

/** Keeps the saved token current: Supabase tokens last about an hour, then get replaced. */
export function useSupabaseSessionSync() {
  useEffect(() => {
    if (!supabaseConfigured) return;
    let stop = () => {};
    let cancelled = false;
    loadSupabase().then((client) => {
      if (cancelled) return;
      const { data } = client.auth.onAuthStateChange((_event, session) => {
        if (session?.access_token) saveToken(session.access_token);
      });
      stop = () => data.subscription.unsubscribe();
    });
    return () => {
      cancelled = true;
      stop();
    };
  }, []);
}

export const devTokenAllowed =
  process.env.NODE_ENV !== "production" || process.env.NEXT_PUBLIC_ALLOW_DEV_TOKEN === "true";
