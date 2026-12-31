"use client";

import { useState } from "react";
import { ShareBars } from "@/components/charts";
import { ConnectNotice } from "@/components/layout/connect-notice";
import { Notice, Panel, Tag } from "@/components/ui";
import { dec, Ledger, num, Pager, pct, Toggle } from "@/features/analytics/parts";
import { formatAmount } from "@/lib/format";
import { useStoreData } from "./use-store-data";

interface Segment {
  segment: string;
  label: string;
  customers: number;
  median_recency_days: number;
  median_frequency: number;
  share_of_revenue: number;
  avg_churn_probability?: number | null;
}

interface ChurnModel {
  model: string;
  test: { roc_auc: number | null; pr_auc: number | null; precision: number | null; recall: number | null; f1: number | null; brier: number };
}

interface Segments {
  available: boolean;
  reason?: string;
  run?: { cutoff_date: string };
  segmentation?: {
    customers: number;
    segments: Segment[];
    rules: string;
    comparison: { kmeans_silhouette: number | null; rules_silhouette: number | null; adjusted_rand_index: number };
    kmeans: { chosen_k: number };
  };
  churn?: { definition: string; validation: string; champion: string; models: ChurnModel[]; churn_rate: { test: number }; caveat: string } | null;
}

interface Scored {
  customer: string;
  segment: string;
  frequency: number;
  monetary_minor: number;
  last_order_date: string;
  churn_probability: number | null;
  risk_factors: Array<{ text: string }>;
}

interface Rule {
  a_sku: string;
  a_name: string;
  b_sku: string;
  b_name: string;
  orders_together: number;
  confidence_a_to_b: number;
  lift: number;
}

type Sort = "churn" | "monetary" | "frequency" | "recency";
const SORTS: Array<{ value: Sort; label: string }> = [
  { value: "churn", label: "Churn risk" },
  { value: "monetary", label: "Spend" },
  { value: "frequency", label: "Orders" },
  { value: "recency", label: "Longest silent" },
];

export function Customers() {
  const seg = useStoreData<Segments>("/customer-segments");
  const [segment, setSegment] = useState("all");
  const [sort, setSort] = useState<Sort>("churn");
  const [offset, setOffset] = useState(0);
  const limit = 20;
  const q = new URLSearchParams({ sort, limit: String(limit), offset: String(offset) });
  if (segment !== "all") q.set("segment", segment);
  const scores = useStoreData<{ available: boolean; total: number; items: Scored[] }>(`/customer-scores?${q}`);
  const basket = useStoreData<{ available: boolean; rules: Rule[]; report?: { transactions: number; caveat: string } }>(
    "/basket-rules?limit=12"
  );
  const s = seg.data;

  return (
    <>
      <header>
        <h1 className="headline text-[clamp(44px,7vw,88px)]">Customers</h1>
        <p className="mt-3 max-w-[70ch] text-[15px] text-smoke">
          Segments, churn risk and products bought together, from models retrained after every import. Scores are
          probabilities learned from past orders, not certainties.
        </p>
      </header>
      {seg.error && <Notice tone="error">{seg.error}</Notice>}
      <ConnectNotice>Load orders with customer ids to see customer intelligence.</ConnectNotice>
      {s && !s.available && <Notice tone="info">{s.reason}</Notice>}

      {s?.available && s.segmentation && (
        <Panel
          title={`Segments (${num(s.segmentation.customers)} customers)`}
          aside={s.run && <span className="text-[14px] text-smoke">Data to {s.run.cutoff_date}</span>}
        >
          <Ledger label="Segments" rows={s.segmentation.segments} rowKey={(r) => r.segment} columns={[
            { key: "s", label: "Segment", render: (r) => <span className="font-semibold">{r.label}</span> },
            { key: "c", label: "Customers", numeric: true, render: (r) => num(r.customers) },
            { key: "r", label: "Median days since order", numeric: true, render: (r) => num(r.median_recency_days) },
            { key: "f", label: "Median orders", numeric: true, render: (r) => num(r.median_frequency, 1) },
            { key: "v", label: "Share of revenue", numeric: true, render: (r) => pct(r.share_of_revenue) },
            { key: "p", label: "Average churn risk", numeric: true, render: (r) => pct(r.avg_churn_probability) },
          ]} />
          <p className="mt-4 text-[14px] text-smoke">Rules: {s.segmentation.rules}.</p>
          <p className="mt-1 text-[14px] text-smoke">
            K-Means (k={s.segmentation.kmeans.chosen_k}) on the same recency, frequency and spend scores a silhouette of{" "}
            {dec(s.segmentation.comparison.kmeans_silhouette)} against {dec(s.segmentation.comparison.rules_silhouette)} for
            the rules (agreement {dec(s.segmentation.comparison.adjusted_rand_index)}). The rules are shown because a
            merchant can act on them.
          </p>
        </Panel>
      )}

      {s?.available && s.churn && (
        <Panel title="Churn model">
          <p className="mb-4 text-[15px]">
            {s.churn.definition} {s.churn.validation}
          </p>
          <Ledger label="Churn models" rows={s.churn.models} rowKey={(r) => r.model} columns={[
            {
              key: "m",
              label: "Model",
              render: (r) => (
                <span className="font-semibold">
                  {r.model.replaceAll("_", " ")} {r.model === s.churn!.champion && <Tag tone="good">in use</Tag>}
                </span>
              ),
            },
            { key: "a", label: "ROC-AUC", numeric: true, render: (r) => dec(r.test.roc_auc) },
            { key: "p", label: "PR-AUC", numeric: true, render: (r) => dec(r.test.pr_auc) },
            { key: "pr", label: "Precision", numeric: true, render: (r) => dec(r.test.precision) },
            { key: "re", label: "Recall", numeric: true, render: (r) => dec(r.test.recall) },
            { key: "f", label: "F1", numeric: true, render: (r) => dec(r.test.f1) },
            { key: "b", label: "Brier", numeric: true, render: (r) => dec(r.test.brier) },
          ]} />
          <p className="mt-3 text-[14px] text-smoke">
            Churn rate on the test snapshot: {pct(s.churn.churn_rate.test)}. {s.churn.caveat}
          </p>
        </Panel>
      )}

      {scores.data?.available && (
        <Panel title="Customers" aside={<Toggle label="Sort customers" value={sort} options={SORTS} onChange={(v) => { setSort(v); setOffset(0); }} />}>
          {s?.segmentation && (
            <div className="mb-4">
              <Toggle
                label="Segment filter"
                value={segment}
                onChange={(v) => { setSegment(v); setOffset(0); }}
                options={[{ value: "all", label: "All" }, ...s.segmentation.segments.map((x) => ({ value: x.segment, label: x.label }))]}
              />
            </div>
          )}
          <Ledger label="Scored customers" rows={scores.data.items} rowKey={(r) => r.customer} columns={[
            { key: "c", label: "Customer", render: (r) => <span className="font-mono text-[14px]">{r.customer}</span> },
            { key: "s", label: "Segment", render: (r) => r.segment.replace("_", " ") },
            { key: "o", label: "Orders", numeric: true, render: (r) => num(r.frequency) },
            { key: "m", label: "Spend", numeric: true, render: (r) => formatAmount(r.monetary_minor) },
            { key: "l", label: "Last order", render: (r) => r.last_order_date },
            { key: "p", label: "Churn risk", numeric: true, render: (r) => pct(r.churn_probability) },
            { key: "w", label: "What raises it", render: (r) => <span className="text-[14px] text-smoke">{r.risk_factors.map((f) => f.text).join("; ") || "—"}</span> },
          ]} />
          <Pager offset={offset} limit={limit} total={scores.data.total} onPage={setOffset} />
        </Panel>
      )}

      {basket.data?.available && basket.data.rules.length > 0 && (
        <Panel title="Bought together">
          <ShareBars items={basket.data.rules.map((r) => ({
            key: `${r.a_sku}|${r.b_sku}`,
            label: `${r.a_name} + ${r.b_name}`,
            detail: `${num(r.orders_together)} orders · in ${pct(r.confidence_a_to_b)} of ${r.a_name} orders`,
            value: r.lift,
            text: `lift ${r.lift.toFixed(1)}`,
          }))} />
          <p className="mt-4 text-[14px] text-smoke">
            From {num(basket.data.report?.transactions)} orders. {basket.data.report?.caveat}
          </p>
        </Panel>
      )}
    </>
  );
}
