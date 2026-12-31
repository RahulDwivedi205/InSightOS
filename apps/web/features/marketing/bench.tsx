"use client";

import { createContext, useContext, useMemo, useState, type ReactNode } from "react";
import { DEMO_LINES, type DemoLine } from "@/lib/demo-store";

/* One set of switches for the homepage: the order bench changes them and the AI analyst's
   sample answer reads the same totals, so the two can never disagree. */

export interface BenchOrder {
  order: string;
  lines: DemoLine[];
  refund: number;
}

export const BENCH_ORDERS: BenchOrder[] = [...new Set(DEMO_LINES.map((l) => l.order))].map((order) => {
  const lines = DEMO_LINES.filter((l) => l.order === order);
  return { order, lines, refund: lines.reduce((sum, l) => sum + (l.refund ?? 0), 0) };
});

export const START_CANCELED = new Set(DEMO_LINES.filter((l) => l.canceled).map((l) => l.order));
export const START_REFUNDED = new Set(BENCH_ORDERS.filter((o) => o.refund > 0).map((o) => o.order));

export interface BenchTotals {
  gross: number;
  discounts: number;
  refunds: number;
  net: number;
  orders: number;
  units: number;
}

/** The API's daily-metric rules (docs/metric-dictionary.md): cancelled orders count for
    nothing; refunds come off the net of the order they belong to. */
export function benchTotals(canceled: ReadonlySet<string>, refunded: ReadonlySet<string>): BenchTotals {
  const counted = BENCH_ORDERS.filter((o) => !canceled.has(o.order));
  const lines = counted.flatMap((o) => o.lines);
  const gross = lines.reduce((sum, l) => sum + l.minor, 0);
  const discounts = lines.reduce((sum, l) => sum + l.discount, 0);
  const refunds = counted.reduce((sum, o) => sum + (refunded.has(o.order) ? o.refund : 0), 0);
  return {
    gross,
    discounts,
    refunds,
    net: gross - discounts - refunds,
    orders: counted.length,
    units: lines.reduce((sum, l) => sum + l.qty, 0),
  };
}

const sameSet = (a: ReadonlySet<string>, b: ReadonlySet<string>) => a.size === b.size && [...a].every((x) => b.has(x));

interface Bench {
  canceled: ReadonlySet<string>;
  refunded: ReadonlySet<string>;
  toggleCanceled: (order: string) => void;
  toggleRefunded: (order: string) => void;
  reset: () => void;
  totals: BenchTotals;
  /** True while the switches are as the demo store was loaded. */
  pristine: boolean;
}

const BenchContext = createContext<Bench | null>(null);

function toggled(set: ReadonlySet<string>, key: string): Set<string> {
  const next = new Set(set);
  if (!next.delete(key)) next.add(key);
  return next;
}

export function BenchProvider({ children }: { children: ReactNode }) {
  const [canceled, setCanceled] = useState<ReadonlySet<string>>(START_CANCELED);
  const [refunded, setRefunded] = useState<ReadonlySet<string>>(START_REFUNDED);
  const value = useMemo<Bench>(
    () => ({
      canceled,
      refunded,
      toggleCanceled: (order) => setCanceled((s) => toggled(s, order)),
      toggleRefunded: (order) => setRefunded((s) => toggled(s, order)),
      reset: () => {
        setCanceled(START_CANCELED);
        setRefunded(START_REFUNDED);
      },
      totals: benchTotals(canceled, refunded),
      pristine: sameSet(canceled, START_CANCELED) && sameSet(refunded, START_REFUNDED),
    }),
    [canceled, refunded]
  );
  return <BenchContext.Provider value={value}>{children}</BenchContext.Provider>;
}

export function useBench(): Bench {
  const bench = useContext(BenchContext);
  if (!bench) throw new Error("useBench needs a BenchProvider");
  return bench;
}
