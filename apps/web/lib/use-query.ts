"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { errorMessage } from "./api";

interface Settled<T> {
  key: string;
  data: T | null;
  error: string | null;
}

/**
 * Load data for a key, again whenever the key changes. A null key loads nothing.
 * Only the newest request may update the screen, so a slow old response can't replace a new one.
 */
export function useQuery<T>(
  key: string | null,
  load: (signal: AbortSignal) => Promise<T>,
  { keepPrevious = false }: { keepPrevious?: boolean } = {}
) {
  const [settled, setSettled] = useState<Settled<T> | null>(null);
  const [loading, setLoading] = useState(false);
  const loadRef = useRef(load);
  loadRef.current = load;
  const active = useRef<AbortController | null>(null);

  const reload = useCallback(async () => {
    active.current?.abort();
    if (key === null) {
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    active.current = controller;
    setLoading(true);
    try {
      const data = await loadRef.current(controller.signal);
      if (!controller.signal.aborted) setSettled({ key, data, error: null });
    } catch (err) {
      if (!controller.signal.aborted) {
        setSettled((prev) => ({ key, data: prev?.data ?? null, error: errorMessage(err) }));
      }
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }, [key]);

  useEffect(() => {
    reload();
    return () => active.current?.abort();
  }, [reload]);

  const current = settled && key !== null && settled.key === key ? settled : null;
  const shown = current ?? (keepPrevious && key !== null ? settled : null);
  return {
    data: shown?.data ?? null,
    error: current?.error ?? null,
    loading,
    reload,
    setData: useCallback((data: T) => key !== null && setSettled({ key, data, error: null }), [key]),
  };
}
