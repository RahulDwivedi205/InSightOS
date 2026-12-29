"use client";

import { useSyncExternalStore } from "react";

/* The browser session: the API tokens and the store being viewed. All reads and writes go through
   this file, so every screen updates when any of them changes.
   The access token lasts 15 minutes; the refresh token (30 days) gets a new one, see lib/api.ts. */

const TOKEN_KEY = "insightos_token";
const REFRESH_KEY = "insightos_refresh_token";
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

/** A bare access token (developer token form): no refresh, it simply expires. */
export const saveToken = (token: string) => {
  window.localStorage.removeItem(REFRESH_KEY);
  write(TOKEN_KEY, token.trim());
};

export interface TokenPair {
  access_token: string;
  refresh_token: string;
}

export function saveTokens(tokens: TokenPair) {
  window.localStorage.setItem(REFRESH_KEY, tokens.refresh_token);
  write(TOKEN_KEY, tokens.access_token);
}

/** Forgets the signed-in user on this browser (the chosen store too: it belongs to them). */
export function clearSession() {
  window.localStorage.removeItem(REFRESH_KEY);
  window.localStorage.removeItem(STORE_KEY);
  write(TOKEN_KEY, null);
}

export const readAccessToken = () => window.localStorage.getItem(TOKEN_KEY) ?? "";
export const readRefreshToken = () => window.localStorage.getItem(REFRESH_KEY) ?? "";
export const readStoreId = () => window.localStorage.getItem(STORE_KEY) ?? "";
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
const onServer = () => null;

export function useSession(): Session {
  const token = useSyncExternalStore<string | null>(subscribe, readToken, onServer);
  const storeId = useSyncExternalStore<string | null>(subscribe, readStoreId, onServer);
  return { token: token ?? "", storeId: storeId ?? "", ready: token !== null };
}

export const devTokenAllowed =
  process.env.NODE_ENV !== "production" || process.env.NEXT_PUBLIC_ALLOW_DEV_TOKEN === "true";
