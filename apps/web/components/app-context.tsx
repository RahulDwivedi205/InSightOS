"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import { apiRequest, type Store, type Workspace } from "@/lib/api";
import { getSupabaseClient } from "@/lib/supabase";

interface AppContextValue {
  token: string;
  userEmail: string | null;
  workspaces: Workspace[];
  activeStore: Store | null;
  storeId: string;
  loadingContext: boolean;
  setToken: (token: string, email?: string | null) => void;
  setStoreId: (storeId: string) => void;
  refreshWorkspaces: (overrideToken?: string) => Promise<void>;
  refreshActiveStore: (overrideStoreId?: string, overrideToken?: string) => Promise<Store | null>;
  signOut: () => Promise<void>;
}

const AppContext = createContext<AppContextValue | null>(null);

export function AppProvider({ children }: { children: ReactNode }) {
  const [token, setTokenState] = useState("");
  const [userEmail, setUserEmail] = useState<string | null>(null);
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [storeId, setStoreIdState] = useState("");
  const [activeStore, setActiveStore] = useState<Store | null>(null);
  const [loadingContext, setLoadingContext] = useState(true);

  const setToken = useCallback((nextToken: string, email?: string | null) => {
    const trimmed = nextToken.trim();
    setTokenState(trimmed);
    if (trimmed) {
      window.localStorage.setItem("insightos_token", trimmed);
    } else {
      window.localStorage.removeItem("insightos_token");
    }
    if (email !== undefined) {
      setUserEmail(email);
      if (email) {
        window.localStorage.setItem("insightos_user_email", email);
      } else {
        window.localStorage.removeItem("insightos_user_email");
      }
    }
  }, []);

  const setStoreId = useCallback((nextId: string) => {
    setStoreIdState(nextId);
    if (nextId) {
      window.localStorage.setItem("insightos_store_id", nextId);
    } else {
      window.localStorage.removeItem("insightos_store_id");
      setActiveStore(null);
    }
  }, []);

  const refreshWorkspaces = useCallback(
    async (overrideToken?: string) => {
      const t = overrideToken ?? token;
      if (!t) {
        setWorkspaces([]);
        return;
      }
      try {
        const list = await apiRequest<Workspace[]>("/workspaces", t);
        setWorkspaces(list);
      } catch {
        setWorkspaces([]);
      }
    },
    [token]
  );

  const refreshActiveStore = useCallback(
    async (overrideStoreId?: string, overrideToken?: string): Promise<Store | null> => {
      const s = overrideStoreId ?? storeId;
      const t = overrideToken ?? token;
      if (!s || !t) {
        setActiveStore(null);
        return null;
      }
      try {
        const st = await apiRequest<Store>(`/stores/${s}`, t);
        setActiveStore(st);
        return st;
      } catch {
        setActiveStore(null);
        return null;
      }
    },
    [storeId, token]
  );

  useEffect(() => {
    let mounted = true;
    const supabase = getSupabaseClient();
    const savedToken = window.localStorage.getItem("insightos_token") ?? "";
    const savedEmail = window.localStorage.getItem("insightos_user_email");
    const savedStore = window.localStorage.getItem("insightos_store_id") ?? "";

    if (savedToken) setTokenState(savedToken);
    if (savedEmail) setUserEmail(savedEmail);
    if (savedStore) setStoreIdState(savedStore);

    async function hydrate() {
      let activeToken = savedToken;
      if (supabase) {
        const { data } = await supabase.auth.getSession();
        if (data.session?.access_token && mounted) {
          activeToken = data.session.access_token;
          setToken(activeToken, data.session.user.email ?? null);
        }
      }
      if (activeToken && mounted) {
        await Promise.all([
          refreshWorkspaces(activeToken),
          savedStore ? refreshActiveStore(savedStore, activeToken) : Promise.resolve(null),
        ]);
      }
      if (mounted) setLoadingContext(false);
    }

    hydrate();

    if (supabase) {
      const { data: sub } = supabase.auth.onAuthStateChange((_event, session) => {
        if (session?.access_token) {
          setToken(session.access_token, session.user.email ?? null);
        }
      });
      return () => {
        mounted = false;
        sub.subscription.unsubscribe();
      };
    }

    return () => {
      mounted = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (token && storeId) {
      refreshActiveStore(storeId, token);
    }
  }, [token, storeId, refreshActiveStore]);

  const signOut = useCallback(async () => {
    const supabase = getSupabaseClient();
    if (supabase) {
      await supabase.auth.signOut().catch(() => {});
    }
    setToken("", null);
    setStoreId("");
    setWorkspaces([]);
    setActiveStore(null);
  }, [setStoreId, setToken]);

  return (
    <AppContext.Provider
      value={{
        token,
        userEmail,
        workspaces,
        activeStore,
        storeId,
        loadingContext,
        setToken,
        setStoreId,
        refreshWorkspaces,
        refreshActiveStore,
        signOut,
      }}
    >
      {children}
    </AppContext.Provider>
  );
}

export function useAppContext(): AppContextValue {
  const ctx = useContext(AppContext);
  if (!ctx) {
    throw new Error("useAppContext must be used inside AppProvider");
  }
  return ctx;
}
