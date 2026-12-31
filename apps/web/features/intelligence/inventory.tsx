"use client";

import { useState } from "react";
import { ConnectNotice } from "@/components/layout/connect-notice";
import { FigureStrip, Notice, Panel, Tag } from "@/components/ui";
import { Ledger, num, Pager, Toggle } from "@/features/analytics/parts";
import { useStoreData } from "./use-store-data";

type Status = "out_of_stock" | "reorder_now" | "watch" | "overstock" | "not_selling" | "healthy";

interface Item {
  sku: string;
  name: string;
  category: string;
  stock_on_hand: number;
  lead_time_days: number | null;
  mean_daily_units: number;
  days_of_cover: number | null;
  stockout_date: string | null;
  safety_stock: number | null;
  reorder_point: number | null;
  order_quantity: number | null;
  status: Status;
}

interface Inventory {
  available: boolean;
  reason?: string;
  as_of?: string;
  window_days?: number;
  counts?: Record<Status, number>;
  missing_lead_time?: number;
  items: Item[];
  total?: number;
  assumptions: string[];
}

const LABEL: Record<Status, string> = {
  out_of_stock: "Out of stock",
  reorder_now: "Reorder now",
  watch: "Watch",
  overstock: "Overstock",
  not_selling: "Not selling",
  healthy: "Healthy",
};
const TONE: Record<Status, "solid" | "bad" | "warn" | "neutral" | "good"> = {
  out_of_stock: "solid",
  reorder_now: "bad",
  watch: "warn",
  overstock: "neutral",
  not_selling: "neutral",
  healthy: "good",
};

export function Inventory() {
  const [status, setStatus] = useState<Status | "all">("reorder_now");
  const [offset, setOffset] = useState(0);
  const limit = 25;
  const q = new URLSearchParams({ limit: String(limit), offset: String(offset) });
  if (status !== "all") q.set("status", status);
  const { data, error } = useStoreData<Inventory>(`/inventory?${q}`);

  return (
    <>
      <header>
        <h1 className="headline text-[clamp(44px,7vw,88px)]">Inventory</h1>
        <p className="mt-3 max-w-[70ch] text-[15px] text-smoke">
          Days of cover, safety stock and reorder points from the stock levels and lead times in products.csv, at the
          last 28 days&rsquo; sales rate.
        </p>
      </header>
      {error && <Notice tone="error">{error}</Notice>}
      <ConnectNotice>Import products with stock_on_hand and lead_time_days to see inventory advice.</ConnectNotice>
      {data && !data.available && <Notice tone="info">{data.reason}</Notice>}
      {data?.available && data.counts && (
        <>
          <Panel title={`Stock as of ${data.as_of}`}>
            <FigureStrip items={(Object.keys(LABEL) as Status[]).map((k) => ({
              label: LABEL[k],
              value: num(data.counts![k]),
              tone: (k === "out_of_stock" || k === "reorder_now") && data.counts![k] > 0 ? "bad" as const : undefined,
            }))} />
          </Panel>
          <Panel title="Products">
            <div className="mb-4">
              <Toggle
                label="Status filter"
                value={status}
                onChange={(v) => { setStatus(v); setOffset(0); }}
                options={[{ value: "all" as const, label: "All" }, ...(Object.keys(LABEL) as Status[]).map((k) => ({ value: k, label: LABEL[k] }))]}
              />
            </div>
            <Ledger label="Inventory" rows={data.items} rowKey={(r) => r.sku} empty="No products in this status." columns={[
              { key: "p", label: "Product", render: (r) => <><span className="font-semibold">{r.name}</span><span className="block font-mono text-[13px] text-smoke">{r.sku}</span></> },
              { key: "s", label: "Status", render: (r) => <Tag tone={TONE[r.status]}>{LABEL[r.status]}</Tag> },
              { key: "o", label: "In stock", numeric: true, render: (r) => num(r.stock_on_hand) },
              { key: "d", label: "Sold per day", numeric: true, render: (r) => num(r.mean_daily_units, 2) },
              { key: "c", label: "Days of cover", numeric: true, render: (r) => num(r.days_of_cover, 1) },
              { key: "l", label: "Lead time", numeric: true, render: (r) => (r.lead_time_days == null ? "—" : `${r.lead_time_days} d`) },
              { key: "ss", label: "Safety stock", numeric: true, render: (r) => num(r.safety_stock, 0) },
              { key: "rp", label: "Reorder point", numeric: true, render: (r) => num(r.reorder_point, 0) },
              { key: "q", label: "Order", numeric: true, render: (r) => num(r.order_quantity) },
            ]} />
            <Pager offset={offset} limit={limit} total={data.total ?? 0} onPage={setOffset} />
          </Panel>
          <Panel title="Assumptions">
            <ul className="space-y-1.5 text-[15px]">
              {data.assumptions.map((a) => <li key={a}>· {a}</li>)}
            </ul>
            {(data.missing_lead_time ?? 0) > 0 && (
              <p className="mt-3 text-[14px] text-smoke">{num(data.missing_lead_time)} products have no lead time, so they get no reorder point.</p>
            )}
          </Panel>
        </>
      )}
    </>
  );
}
