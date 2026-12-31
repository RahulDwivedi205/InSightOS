"use client";

import { useState } from "react";
import Link from "next/link";
import { Download, Printer } from "lucide-react";
import { DailyColumns, ShareBars } from "@/components/charts";
import { ConnectNotice } from "@/components/layout/connect-notice";
import { FigureStrip, Notice, Panel, SelectField, Tag, TextField } from "@/components/ui";
import { QuickRanges } from "@/features/dashboard/filter-bar";
import { historyNote } from "@/lib/data-range";
import { formatMoney, plural, shortDate } from "@/lib/format";
import { ChangeText, Ledger, Limitations, money, num, Pager, pct, Toggle, type Column } from "./parts";
import type {
  CategoryRow,
  Context,
  CustomersSection,
  Overview,
  OrdersSection,
  ProductRow,
  ProductsSection,
  Revenue,
  Section,
} from "./types";
import { filtersQuery, useAnalytics } from "./use-analytics";

const SECTIONS: Array<{ value: Section; label: string }> = [
  { value: "overview", label: "Overview" },
  { value: "revenue", label: "Revenue" },
  { value: "customers", label: "Customers" },
  { value: "products", label: "Products" },
  { value: "orders", label: "Orders" },
];

export function Analytics() {
  const a = useAnalytics();
  const view = a.view;
  const d: Context | null = view?.data ?? null;
  const f = a.filters;
  const label = SECTIONS.find((s) => s.value === a.section)!.label.toLowerCase();
  // Category and region lists come with every answer; keep the last ones while a section loads,
  // so a chosen filter stays in its list.
  const [lists, setLists] = useState<Context["filters"]>({ categories: [], regions: [] });
  if (d && d.filters !== lists && (d.filters.categories.join() !== lists.categories.join()
    || d.filters.regions.join() !== lists.regions.join())) {
    setLists(d.filters);
  }
  const note = f ? historyNote(f.start, a.dataRange) : null;

  return (
    <>
      <header className="flex flex-wrap items-end justify-between gap-5">
        <div>
          <h1 className="headline text-[clamp(44px,7vw,88px)]">Analytics</h1>
          {d && (
            <p className="mt-3 text-[15px] text-smoke">
              Data version v{d.data_version}, {d.currency}, {d.timezone}.
              {d.data_range && ` Orders from ${d.data_range.first} to ${d.data_range.last}.`} Formulas:
              metric dictionary in the docs.
            </p>
          )}
        </div>
        {f && (
          <Link href={`/report?${filtersQuery(f)}`} className="btn btn-line">
            <Printer className="h-[18px] w-[18px]" aria-hidden="true" />
            Printable report
          </Link>
        )}
      </header>

      <Toggle label="Section" value={a.section} options={SECTIONS} onChange={a.setSection} />

      {f && (
        <section aria-label="Filters" className="flex flex-wrap items-end gap-x-4 gap-y-4">
          <QuickRanges start={f.start} end={f.end} first={a.dataRange?.first} last={a.dataRange?.last}
            onChange={(r) => a.setFilters(r)} />
          <TextField id="a-start" label="Start (inclusive)" type="date" value={f.start}
            onChange={(e) => a.setFilters({ start: e.target.value })} className="min-w-[140px] flex-1" />
          <TextField id="a-end" label="End (exclusive)" type="date" value={f.end}
            onChange={(e) => a.setFilters({ end: e.target.value })} className="min-w-[140px] flex-1" />
          <SelectField id="a-category" label="Category" value={f.category}
            onChange={(e) => a.setFilters({ category: e.target.value })}
            options={[{ value: "all", label: "All categories" }, ...withChosen(lists.categories, f.category)]}
            className="min-w-[160px] flex-1" />
          {(lists.regions.length > 0 || f.region !== "all") && (
            <SelectField id="a-region" label="Region" value={f.region}
              onChange={(e) => a.setFilters({ region: e.target.value })}
              options={[{ value: "all", label: "All regions" }, ...withChosen(lists.regions, f.region)]}
              className="min-w-[160px] flex-1" />
          )}
          <SelectField id="a-compare" label="Compare with" value={f.compare}
            onChange={(e) => a.setFilters({ compare: e.target.value as typeof f.compare })}
            options={[
              { value: "previous", label: "Previous period" },
              { value: "yoy", label: "Same dates last year" },
              { value: "none", label: "No comparison" },
            ]}
            className="min-w-[170px] flex-1" />
        </section>
      )}

      {a.error && <Notice tone="error">{a.error}</Notice>}
      {a.queryError && (
        <Notice
          tone="error"
          action={
            <button type="button" onClick={() => void a.reload()} disabled={a.loading}
              className="shrink-0 font-semibold underline underline-offset-4">
              Try again
            </button>
          }
        >
          Couldn&rsquo;t load the {label} figures. {a.queryError}
        </Notice>
      )}
      <ConnectNotice>Finish store setup and load some orders, and your analytics will appear here.</ConnectNotice>

      {a.connected && !view && a.loading && !a.queryError && (
        <p role="status" className="text-[15px] text-smoke">Loading the {label} figures...</p>
      )}

      {a.connected && view && f && (
        <div className={`space-y-6 transition-opacity duration-200 ${a.loading ? "opacity-60" : ""}`} aria-busy={a.loading}>
          {view.data.comparison && (
            <p className="text-[14px] text-smoke">
              {view.data.period.start} to {view.data.period.end_exclusive} compared with {view.data.comparison.start} to{" "}
              {view.data.comparison.end_exclusive} (end exclusive).
            </p>
          )}
          {note && <p className="text-[14px] text-smoke">{note}</p>}
          {view.section === "overview" && <OverviewView d={view.data} />}
          {view.section === "revenue" && (
            <RevenueView d={view.data} granularity={f.granularity} focus={a.focus}
              categoryFiltered={f.category !== "all"}
              onGranularity={(g) => a.setFilters({ granularity: g })}
              onExport={a.exportCsv} exporting={a.exporting} />
          )}
          {view.section === "customers" && <CustomersView d={view.data} />}
          {view.section === "products" && (
            <ProductsView d={view.data} table={a.table} limit={a.limit} onTable={a.setTable}
              onExport={() => a.exportCsv("products")} exporting={a.exporting} />
          )}
          {view.section === "orders" && (
            <OrdersView d={view.data} regionFiltered={f.region !== "all"}
              onExport={() => a.exportCsv("regions")} exporting={a.exporting} />
          )}
          <Limitations items={view.data.limitations} />
        </div>
      )}
    </>
  );
}

/** A select's options, with the chosen value kept even if the latest list lacks it (a link's filter). */
function withChosen(options: string[], chosen: string) {
  return chosen !== "all" && !options.includes(chosen) ? [...options, chosen] : options;
}

function ExportButton({ onClick, busy, children = "Export CSV" }: { onClick: () => void; busy: boolean; children?: string }) {
  return (
    <button type="button" disabled={busy} onClick={onClick} className="btn btn-sm btn-line">
      <Download className="h-4 w-4" aria-hidden="true" />
      {children}
    </button>
  );
}

function OverviewView({ d }: { d: Overview }) {
  const m = d.metrics;
  const c = d.changes ?? {};
  const cur = d.currency;
  return (
    <>
      <Panel title="Sales">
        <FigureStrip items={[
          { label: "Net sales", value: <>{money(m.net_sales_minor, cur)}<ChangeText change={c.net_sales_minor} /></> },
          { label: "Orders", value: <>{num(m.orders)}<ChangeText change={c.orders} /></> },
          { label: "Average order", value: <>{money(m.aov_minor, cur)}<ChangeText change={c.aov_minor} /></> },
          { label: "Units", value: <>{num(m.units)}<ChangeText change={c.units} /></> },
        ]} />
      </Panel>
      <Panel title="Quality of sales">
        <FigureStrip items={[
          { label: "Discount rate", value: <>{pct(m.discount_rate)}<ChangeText change={c.discount_rate} invert /></> },
          { label: "Refund rate", value: <>{pct(m.refund_rate)}<ChangeText change={c.refund_rate} invert from={pct} /></> },
          { label: "Return rate (units)", value: <>{pct(m.return_rate)}<ChangeText change={c.return_rate} invert /></> },
          { label: "Cancellation rate", value: <>{pct(m.cancellation_rate)}<ChangeText change={c.cancellation_rate} invert from={pct} /></> },
        ]} />
      </Panel>
      <div className="grid gap-6 xl:grid-cols-2">
        <Panel title="Customers">
          {m.customers == null ? <p className="text-smoke">Orders carry no customer ids.</p> : (
            <FigureStrip items={[
              { label: "Customers", value: <>{num(m.customers)}<ChangeText change={c.customers} /></> },
              { label: "New", value: <>{num(m.new_customers)}<ChangeText change={c.new_customers} /></> },
              { label: "Repeat purchase rate", value: pct(m.repeat_purchase_rate) },
              { label: "Retained from comparison", value: pct(d.retention_rate) },
            ]} />
          )}
        </Panel>
        <Panel title="Profit">
          {m.gross_profit_minor == null ? <p className="text-smoke">No product costs imported, so profit is not shown.</p> : (
            <FigureStrip items={[
              { label: "Gross profit", value: <>{money(m.gross_profit_minor, cur)}<ChangeText change={c.gross_profit_minor} /></> },
              { label: "Gross margin", value: pct(m.gross_margin) },
              { label: "Sales with a known cost", value: pct(m.cost_coverage) },
            ]} />
          )}
        </Panel>
      </div>
    </>
  );
}

function categoryColumns(cur: string, focus?: string, categoryFiltered = false): Column<CategoryRow>[] {
  return [
    {
      key: "c", label: "Category",
      render: (r) => (
        <span className="inline-flex flex-wrap items-center gap-2">
          <span className="font-semibold">{r.category}</span>
          {r.category === focus && <Tag tone="warn">From the insight</Tag>}
        </span>
      ),
    },
    { key: "n", label: "Net sales", numeric: true, render: (r) => money(r.net_sales_minor, cur) },
    // With a category filter the table holds that category only; its share is the deliberately
    // broader comparison, against every category.
    { key: "s", label: categoryFiltered ? "Share of all categories" : "Share", numeric: true, render: (r) => pct(r.share_of_net) },
    { key: "g", label: "Growth", numeric: true, render: (r) => (r.growth_pct == null ? "—" : `${r.growth_pct > 0 ? "+" : ""}${r.growth_pct.toFixed(1)}%`) },
    { key: "o", label: "Orders", numeric: true, render: (r) => num(r.orders) },
    { key: "r", label: "Refund rate", numeric: true, render: (r) => pct(r.refund_rate) },
    { key: "m", label: "Margin", numeric: true, render: (r) => pct(r.gross_margin) },
  ];
}

function RevenueView({ d, granularity, focus, categoryFiltered, onGranularity, onExport, exporting }: {
  d: Revenue;
  granularity: "day" | "week" | "month";
  focus?: string;
  categoryFiltered: boolean;
  onGranularity: (g: "day" | "week" | "month") => void;
  onExport: (name: "revenue" | "categories") => void;
  exporting: boolean;
}) {
  const [active, setActive] = useState<string | null>(null);
  const cur = d.currency;
  const m = d.metrics;
  const c = d.changes ?? {};
  return (
    <>
      {m && (
        <Panel title="Net sales in this period">
          <FigureStrip items={[
            { label: "Net sales", value: <>{money(m.net_sales_minor, cur)}<ChangeText change={c.net_sales_minor} /></> },
            { label: "Orders", value: <>{num(m.orders)}<ChangeText change={c.orders} /></> },
            { label: "Average order", value: <>{money(m.aov_minor, cur)}<ChangeText change={c.aov_minor} /></> },
            { label: "Units", value: <>{num(m.units)}<ChangeText change={c.units} /></> },
          ]} />
        </Panel>
      )}
      <Panel
        title="Net sales over time"
        aside={
          <div className="flex flex-wrap items-center gap-3">
            <Toggle label="Granularity" value={granularity} onChange={onGranularity}
              options={[{ value: "day", label: "Day" }, { value: "week", label: "Week" }, { value: "month", label: "Month" }]} />
            <ExportButton onClick={() => onExport("revenue")} busy={exporting} />
          </div>
        }
      >
        {d.series.length === 0 ? <p className="text-smoke">No sales in this period.</p> : (
          <div className="pt-6">
            <DailyColumns active={active} onActive={setActive}
              data={d.series.map((p) => ({
                date: p.period_start,
                value: p.net_sales_minor / 100,
                label: formatMoney(p.net_sales_minor, cur),
                detail: plural(p.orders, "order"),
              }))} />
          </div>
        )}
      </Panel>
      <div className="grid gap-6 xl:grid-cols-3">
        <Panel title="Discounts">
          <FigureStrip items={[
            { label: "Discounts", value: money(d.discount_impact.discount_minor, cur) },
            { label: "Of gross sales", value: pct(d.discount_impact.discount_rate) },
          ]} />
        </Panel>
        <Panel title="Refunds and returns">
          <FigureStrip items={[
            { label: "Refunded", value: money(d.refund_impact.refunded_minor, cur) },
            { label: "Of gross sales", value: pct(d.refund_impact.refund_rate) },
            { label: "Units returned", value: num(d.refund_impact.returned_units) },
          ]} />
        </Panel>
        <Panel title="Profit">
          {d.profit.gross_profit_minor == null ? <p className="text-smoke">Needs product costs.</p> : (
            <FigureStrip items={[
              { label: "Gross profit", value: money(d.profit.gross_profit_minor, cur) },
              { label: "Margin", value: pct(d.profit.gross_margin) },
            ]} />
          )}
        </Panel>
      </div>
      <Panel title="By category" aside={<ExportButton onClick={() => onExport("categories")} busy={exporting} />}>
        <Ledger label="Revenue by category" rows={d.by_category} rowKey={(r) => r.category}
          columns={categoryColumns(cur, focus, categoryFiltered)} />
      </Panel>
    </>
  );
}

function CustomersView({ d }: { d: CustomersSection }) {
  const m = d.metrics;
  const c = d.changes ?? {};
  if (!d.available.customers) {
    return <Panel title="Customers"><p className="text-smoke">Orders carry no customer ids, so customer metrics are not available.</p></Panel>;
  }
  const months = Math.max(0, ...d.cohorts.cohorts.map((r) => r.retention.length));
  return (
    <>
      <Panel title="Customers in this period">
        <FigureStrip items={[
          { label: "Customers", value: <>{num(m.customers)}<ChangeText change={c.customers} /></> },
          { label: "New", value: <>{num(m.new_customers)}<ChangeText change={c.new_customers} from={(v) => num(v)} /></> },
          { label: "Returning", value: <>{num(m.returning_customers)}<ChangeText change={c.returning_customers} /></> },
          { label: "Repeat purchase rate", value: pct(m.repeat_purchase_rate) },
          { label: "Orders with a customer id", value: pct(m.identified_order_share) },
        ]} />
      </Panel>
      {d.value.available && (
        <Panel title="Customer value (all history to the period end)">
          <FigureStrip items={[
            { label: "Average net per customer", value: money(d.value.avg_net_per_customer_minor, d.currency) },
            { label: "Median net per customer", value: money(d.value.median_net_per_customer_minor, d.currency) },
            { label: "Orders per customer", value: num(d.value.avg_orders_per_customer, 2) },
          ]} />
        </Panel>
      )}
      {d.cohorts.available && (
        <Panel title="Monthly cohorts: share still buying">
          <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Cohort retention">
            <table className="ledger text-[14px]">
              <thead>
                <tr>
                  <th>First order</th>
                  <th className="text-right">Customers</th>
                  {Array.from({ length: months }, (_, i) => <th key={i} className="text-right">M{i}</th>)}
                </tr>
              </thead>
              <tbody>
                {d.cohorts.cohorts.map((r) => (
                  <tr key={r.cohort}>
                    <td className="whitespace-nowrap">{r.cohort}</td>
                    <td className="text-right">{num(r.customers)}</td>
                    {Array.from({ length: months }, (_, i) => (
                      <td key={i} className="text-right">{r.retention[i] == null ? "" : pct(r.retention[i])}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {d.cohorts.partial_last_month && <p className="mt-3 text-[14px] text-smoke">The last month is not complete yet.</p>}
        </Panel>
      )}
      {d.segments.length > 0 && (
        <Panel title="Segments" aside={<Link href="/customers" className="text-[15px] font-semibold underline underline-offset-4">Customer intelligence</Link>}>
          <ShareBars items={d.segments.map((s) => ({
            key: s.segment, label: s.segment.replace("_", " "), detail: `${num(s.customers)} customers`,
            value: s.customers, text: pct(s.share),
          }))} />
        </Panel>
      )}
    </>
  );
}

function ProductsView({ d, table, limit, onTable, onExport, exporting }: {
  d: ProductsSection;
  table: { sort: string; descending: boolean; offset: number; search: string };
  limit: number;
  onTable: (next: Partial<{ sort: string; descending: boolean; offset: number; search: string }>) => void;
  onExport: () => void;
  exporting: boolean;
}) {
  const cur = d.currency;
  const cols: Column<ProductRow>[] = [
    { key: "p", label: "Product", render: (r) => <><span className="font-semibold">{r.name}</span><span className="block font-mono text-[13px] text-smoke">{r.sku}</span></> },
    { key: "c", label: "Category", render: (r) => <span className="text-smoke">{r.category}</span> },
    { key: "n", label: "Net sales", numeric: true, sort: "net_sales", render: (r) => money(r.net_sales_minor, cur) },
    { key: "u", label: "Units", numeric: true, sort: "units", render: (r) => num(r.units) },
    { key: "g", label: "Growth", numeric: true, sort: "growth", render: (r) => (r.growth_pct == null ? "—" : `${r.growth_pct > 0 ? "+" : ""}${r.growth_pct.toFixed(1)}%`) },
    { key: "r", label: "Return rate", numeric: true, sort: "return_rate", render: (r) => pct(r.return_rate) },
    { key: "f", label: "Refunded", numeric: true, sort: "refunded", render: (r) => money(r.refunded_minor, cur) },
    { key: "m", label: "Margin", numeric: true, sort: "margin", render: (r) => pct(r.gross_margin) },
  ];
  return (
    <>
      <Panel title="Concentration">
        <FigureStrip items={[
          { label: "Products that sold", value: num(d.concentration.selling_products) },
          { label: "Top 20% of them", value: num(d.concentration.top_20pct_products) },
          { label: "Their share of net sales", value: pct(d.concentration.top_20pct_share) },
        ]} />
      </Panel>
      <Panel
        title="Products"
        aside={
          <div className="flex flex-wrap items-end gap-3">
            <TextField id="p-search" label="Search" hideLabel placeholder="Search name or SKU" value={table.search}
              onChange={(e) => onTable({ search: e.target.value, offset: 0 })} />
            <ExportButton onClick={onExport} busy={exporting} />
          </div>
        }
      >
        <Ledger label="Products" rows={d.table.items} rowKey={(r) => r.sku} columns={cols} sort={table.sort}
          descending={table.descending}
          onSort={(key) => onTable({ sort: key, descending: key === table.sort ? !table.descending : true, offset: 0 })} />
        <Pager offset={d.table.offset} limit={limit} total={d.table.total} onPage={(offset) => onTable({ offset })} />
      </Panel>
      <div className="grid gap-6 xl:grid-cols-2">
        <Panel title="Falling behind (down 30% or more)">
          <Ledger label="Underperforming products" rows={d.underperforming} rowKey={(r) => r.sku}
            empty="No product fell by 30% or more against the comparison period."
            columns={[cols[0], cols[2], cols[4]]} />
        </Panel>
        <Panel title="Highest return rates (20+ units)">
          <Ledger label="Highest return rates" rows={d.highest_return_rates} rowKey={(r) => r.sku}
            columns={[cols[0], cols[3], cols[5]]} />
        </Panel>
      </div>
    </>
  );
}

function OrdersView({ d, regionFiltered, onExport, exporting }: {
  d: OrdersSection;
  regionFiltered: boolean;
  onExport: () => void;
  exporting: boolean;
}) {
  const m = d.metrics;
  const c = d.changes ?? {};
  const cur = d.currency;
  return (
    <>
      <Panel title="Orders">
        <FigureStrip items={[
          { label: "Eligible orders", value: <>{num(m.orders)}<ChangeText change={c.orders} /></> },
          { label: "Placed (all statuses)", value: num(m.orders_placed) },
          { label: "Cancellation rate", value: <>{pct(m.cancellation_rate)}<ChangeText change={c.cancellation_rate} invert from={pct} /></> },
          { label: "Items per order", value: num(m.units_per_order, 2) },
          { label: "Orders with a refund", value: pct(m.refunded_order_rate) },
        ]} />
      </Panel>
      <div className="grid gap-6 xl:grid-cols-2">
        <Panel title="Status">
          <ShareBars items={d.status.map((s) => ({ key: s.status, label: s.status, detail: plural(s.orders, "order"), value: s.orders, text: pct(s.share) }))} />
        </Panel>
        <Panel title="Products per order">
          <ShareBars items={d.basket_sizes.map((b) => ({ key: b.lines, label: `${b.lines} product${b.lines === "1" ? "" : "s"}`, detail: plural(b.orders, "order"), value: b.orders, text: pct(b.share) }))} />
        </Panel>
      </div>
      {d.available.regions && (
        <Panel title="Regions" aside={<ExportButton onClick={onExport} busy={exporting} />}>
          <Ledger label="Regions" rows={d.regions} rowKey={(r) => r.region} columns={[
            { key: "r", label: "Region", render: (r) => <span className="font-semibold">{r.region}</span> },
            { key: "n", label: "Net sales", numeric: true, render: (r) => money(r.net_sales_minor, cur) },
            { key: "s", label: regionFiltered ? "Share of all regions" : "Share", numeric: true, render: (r) => pct(r.share_of_net) },
            { key: "o", label: "Orders", numeric: true, render: (r) => num(r.orders) },
            { key: "a", label: "Average order", numeric: true, render: (r) => money(r.aov_minor, cur) },
            { key: "c", label: "Cancellations", numeric: true, render: (r) => pct(r.cancellation_rate) },
            { key: "f", label: "Refund rate", numeric: true, render: (r) => pct(r.refund_rate) },
          ]} />
        </Panel>
      )}
      <Panel title="Orders over time">
        <Ledger label="Orders over time" rows={d.series.slice(-31)} rowKey={(r) => r.period_start} columns={[
          { key: "d", label: "Period", render: (r) => shortDate(r.period_start) },
          { key: "o", label: "Orders", numeric: true, render: (r) => num(r.orders) },
          { key: "a", label: "Average order", numeric: true, render: (r) => money(r.aov_minor, cur) },
        ]} />
      </Panel>
    </>
  );
}
