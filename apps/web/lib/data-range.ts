"use client";

import { apiRequest } from "./api";
import { addDays, today } from "./format";
import { useSession } from "./session";
import { useQuery } from "./use-query";

/** First and last store-local days with an eligible order (null before any import). */
export interface DataRange {
  first: string | null;
  last: string | null;
}

export const PRESET_DAYS = [7, 30, 90] as const;
export type PresetDays = (typeof PRESET_DAYS)[number];

/**
 * The last `days` days of data: the period ends on the store's latest order date (not today), so
 * a store whose data stops early (the demo store ends on 27 December 2026, an old export) opens on
 * complete days that have orders. Without a known last day it ends today. End is exclusive.
 */
export function presetRange(days: number, last: string | null | undefined): { start: string; end: string } {
  const end = addDays(last ?? today(), 1);
  return { start: addDays(end, -days), end };
}

/** Which preset (if any) a start/end pair is, for the given data range. */
export function activePreset(start: string, end: string, last: string | null | undefined): PresetDays | null {
  return PRESET_DAYS.find((n) => {
    const r = presetRange(n, last);
    return r.start === start && r.end === end;
  }) ?? null;
}

/**
 * When the chosen period starts before the store's first order, the days before it can't have
 * sales: say so, rather than let a short history look like a slump.
 */
export function historyNote(start: string, range: DataRange | null): string | null {
  if (!range?.first || start >= range.first) return null;
  return `Orders start on ${range.first}, so the days before it in this period have no sales.`;
}

/** GET /stores/{id}/data-range. `settled` turns true once it answered or failed. */
export function useDataRange() {
  const { token, storeId } = useSession();
  const url = `/stores/${storeId}/data-range`;
  const query = useQuery<DataRange>(token && storeId ? `${token}|${url}` : null, (signal) =>
    apiRequest<DataRange>(url, token, { signal })
  );
  return {
    range: query.data,
    settled: query.data !== null || query.error !== null,
    error: query.error ? `Couldn't read the store's order dates, so date presets end today: ${query.error}` : null,
  };
}
