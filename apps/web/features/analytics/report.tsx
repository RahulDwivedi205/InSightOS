"use client";

import { useEffect, useState } from "react";
import { Printer } from "lucide-react";
import { Notice } from "@/components/ui";
import { apiRequest, queryString } from "@/lib/api";
import { useSession } from "@/lib/session";
import { useQuery } from "@/lib/use-query";
import { Limitations, money, num, pct } from "./parts";
import type { OrdersSection, Overview, ProductsSection, Revenue } from "./types";

interface ReportData {
  overview: Overview;
  revenue: Revenue;
  products: ProductsSection;
  orders: OrdersSection;
}

/** The analytics screens' figures on paper: the same API calls with the same filters, laid out
    for printing or "Save as PDF", so the report and the screen always agree. */
export function Report() {
  const { token, storeId } = useSession();
  const [params, setParams] = useState<string | null>(null);
  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    q.set("granularity", "month");
    setParams(q.toString());
  }, []);
  const base = `/stores/${storeId}/analytics`;
  const { data, error, loading } = useQuery<ReportData>(
    token && storeId && params ? `${token}|${base}?${params}` : null,
    async (signal) => {
      const get = <T,>(section: string, extra = "") => apiRequest<T>(`${base}/${section}?${params}${extra}`, token, { signal });
      const [overview, revenue, products, orders] = await Promise.all([
        get<Overview>("overview"),
        get<Revenue>("revenue"),
        get<ProductsSection>("products", `&${queryString({ limit: "20", sort: "net_sales" })}`),
        get<OrdersSection>("orders"),
      ]);
      return { overview, revenue, products, orders };
    }
  );

  if (error) return <Notice tone="error">{error}</Notice>;
  if (!data) return <p className="text-smoke">{loading ? "Preparing the report..." : "Open a store to print its report."}</p>;
  const o = data.overview;
  const m = o.metrics;
  const c = o.changes ?? {};
  const cur = o.currency;
  const chg = (k: string) => (c[k]?.pct == null ? "" : ` (${c[k].pct! > 0 ? "+" : ""}${c[k].pct!.toFixed(1)}%)`);

  return (
    <article className="report space-y-8 rounded-panel bg-white p-6 sm:p-10 print:rounded-none print:p-0">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="title text-[34px]">Sales report</h1>
          <p className="mt-2 text-[15px] text-smoke">
            {o.period.start} to {o.period.end_exclusive} (end exclusive)
            {o.comparison ? `, compared with ${o.comparison.start} to ${o.comparison.end_exclusive}` : ""}. {cur}, {o.timezone},
            data version v{o.data_version}. Generated {new Date().toLocaleString()}.
          </p>
        </div>
        <button type="button" onClick={() => window.print()} className="btn btn-dark print:hidden">
          <Printer className="h-[18px] w-[18px]" aria-hidden="true" />
          Print or save as PDF
        </button>
      </header>

      <section>
        <h2 className="title mb-3 text-[21px]">Summary</h2>
        <table className="ledger text-[14px]">
          <tbody>
            <tr><td>Net sales</td><td className="text-right">{money(m.net_sales_minor, cur)}{chg("net_sales_minor")}</td></tr>
            <tr><td>Gross sales / discounts / refunds</td><td className="text-right">{money(m.gross_sales_minor, cur)} / {money(m.discount_minor, cur)} / {money(m.refunded_minor, cur)}</td></tr>
            <tr><td>Eligible orders / units</td><td className="text-right">{num(m.orders)}{chg("orders")} / {num(m.units)}</td></tr>
            <tr><td>Average order value</td><td className="text-right">{money(m.aov_minor, cur)}{chg("aov_minor")}</td></tr>
            <tr><td>Refund rate / return rate / cancellation rate</td><td className="text-right">{pct(m.refund_rate)} / {pct(m.return_rate)} / {pct(m.cancellation_rate)}</td></tr>
            {m.customers != null && <tr><td>Customers (new / returning)</td><td className="text-right">{num(m.customers)} ({num(m.new_customers)} / {num(m.returning_customers)})</td></tr>}
            {m.gross_profit_minor != null && <tr><td>Gross profit / margin</td><td className="text-right">{money(m.gross_profit_minor, cur)} / {pct(m.gross_margin)}</td></tr>}
          </tbody>
        </table>
      </section>

      <section>
        <h2 className="title mb-3 text-[21px]">By month</h2>
        <table className="ledger text-[14px]">
          <thead><tr><th>Month</th><th className="text-right">Net sales</th><th className="text-right">Orders</th><th className="text-right">Average order</th></tr></thead>
          <tbody>
            {data.revenue.series.map((p) => (
              <tr key={p.period_start}><td>{p.period_start.slice(0, 7)}</td><td className="text-right">{money(p.net_sales_minor, cur)}</td><td className="text-right">{num(p.orders)}</td><td className="text-right">{money(p.aov_minor, cur)}</td></tr>
            ))}
          </tbody>
        </table>
      </section>

      <section>
        <h2 className="title mb-3 text-[21px]">Categories</h2>
        <table className="ledger text-[14px]">
          <thead><tr><th>Category</th><th className="text-right">Net sales</th><th className="text-right">Share</th><th className="text-right">Growth</th><th className="text-right">Refund rate</th></tr></thead>
          <tbody>
            {data.revenue.by_category.map((r) => (
              <tr key={r.category}><td>{r.category}</td><td className="text-right">{money(r.net_sales_minor, cur)}</td><td className="text-right">{pct(r.share_of_net)}</td><td className="text-right">{r.growth_pct == null ? "—" : `${r.growth_pct.toFixed(1)}%`}</td><td className="text-right">{pct(r.refund_rate)}</td></tr>
            ))}
          </tbody>
        </table>
      </section>

      <section>
        <h2 className="title mb-3 text-[21px]">Top 20 products</h2>
        <table className="ledger text-[14px]">
          <thead><tr><th>Product</th><th>SKU</th><th className="text-right">Net sales</th><th className="text-right">Units</th><th className="text-right">Return rate</th></tr></thead>
          <tbody>
            {data.products.table.items.map((r) => (
              <tr key={r.sku}><td>{r.name}</td><td className="font-mono">{r.sku}</td><td className="text-right">{money(r.net_sales_minor, cur)}</td><td className="text-right">{num(r.units)}</td><td className="text-right">{pct(r.return_rate)}</td></tr>
            ))}
          </tbody>
        </table>
      </section>

      {data.orders.available.regions && (
        <section>
          <h2 className="title mb-3 text-[21px]">Regions</h2>
          <table className="ledger text-[14px]">
            <thead><tr><th>Region</th><th className="text-right">Net sales</th><th className="text-right">Orders</th><th className="text-right">Cancellation rate</th></tr></thead>
            <tbody>
              {data.orders.regions.map((r) => (
                <tr key={r.region}><td>{r.region}</td><td className="text-right">{money(r.net_sales_minor, cur)}</td><td className="text-right">{num(r.orders)}</td><td className="text-right">{pct(r.cancellation_rate)}</td></tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      <footer className="space-y-2 border-t border-line pt-4 text-[13px] text-smoke">
        <p>Net sales = gross item sales − discounts − refunds, for paid, fulfilled and completed orders; refunds count on the original sale&rsquo;s date. Formulas: docs/metric-dictionary.md.</p>
        <Limitations items={o.limitations} />
      </footer>
    </article>
  );
}
