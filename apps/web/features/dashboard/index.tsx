"use client";

import { Download } from "lucide-react";
import { Rhythm } from "@/components/charts";
import { PrinterArt } from "@/components/graphics/illustrations";
import { ConnectNotice } from "@/components/layout/connect-notice";
import { Empty, Notice, SweepLink } from "@/components/ui";
import { historyNote } from "@/lib/data-range";
import { formatMoney } from "@/lib/format";
import { DailySales } from "./daily-sales";
import { FilterBar } from "./filter-bar";
import { findInsights } from "./insights";
import { NetSalesHero } from "./net-sales-hero";
import { TopProducts } from "./top-products";
import { useDashboard } from "./use-dashboard";

const DAYS_FOR_RHYTHM = 14;

export function Dashboard() {
  const { data, error, loading, connected, filters, dataRange, setFilters, reload, exportCsv, exporting } =
    useDashboard();
  const note = historyNote(filters.start, dataRange);
  const insights = data ? findInsights(data) : [];

  return (
    <>
      <header className="flex flex-wrap items-end justify-between gap-5">
        <div>
          <h1 className="headline text-[clamp(44px,7vw,88px)]">Dashboard</h1>
          {data && (
            <p className="mt-3 text-[15px] text-smoke">
              Data version v{data.kpis.data_version}, {data.kpis.currency}, {data.kpis.timezone}.
              Coverage: <strong className="font-semibold text-ink">{data.kpis.coverage}</strong>.
              {!data.kpis.refunds_available && " Refunds unavailable (showing sales after discounts)."}
            </p>
          )}
        </div>
        <button type="button" disabled={!data || exporting} onClick={exportCsv} className="btn btn-line">
          <Download className="h-[18px] w-[18px]" aria-hidden="true" />
          Export CSV
        </button>
      </header>

      <FilterBar
        filters={filters}
        categories={data?.categories ?? []}
        first={dataRange?.first}
        last={dataRange?.last}
        loading={loading}
        disabled={!connected}
        onChange={setFilters}
        onApply={reload}
      />
      {error && <Notice tone="error">{error}</Notice>}
      {connected && dataRange?.last && (
        <p className="text-[14px] text-smoke">
          Latest order date: {dataRange.last}. Quick ranges end there.{note ? ` ${note}` : ""}
        </p>
      )}
      <ConnectNotice>
        Finish store setup and load some orders, and your sales figures will appear here.
      </ConnectNotice>

      {connected && data && data.points.length === 0 && (
        <Empty
          art={<PrinterArt />}
          title="Nothing sold in these dates"
          action={<SweepLink href="/data" tone="dark">Import orders</SweepLink>}
        >
          Pick another range above, or import the orders for this one.
        </Empty>
      )}

      {connected && data && data.points.length > 0 && (
        <div
          className={`space-y-6 transition-opacity duration-200 ${loading ? "opacity-60" : ""}`}
          aria-busy={loading}
        >
          <NetSalesHero {...data} />

          {insights.length > 0 && (
            <section aria-label="What stands out" className="grid gap-x-10 gap-y-7 py-4 md:grid-flow-col md:auto-cols-fr">
              {insights.map((i) => (
                <p key={i.key} className="border-l-4 border-ink pl-5 text-[17px] leading-snug">
                  <span className="figure mb-1.5 block text-[clamp(32px,3.6vw,50px)]">{i.figure}</span>
                  {i.text}
                </p>
              ))}
            </section>
          )}

          <DailySales points={data.points} currency={data.kpis.currency} />

          <div className={data.points.length >= DAYS_FOR_RHYTHM ? "grid grid-cols-1 gap-6 xl:grid-cols-[5fr_6fr]" : undefined}>
            {data.points.length >= DAYS_FOR_RHYTHM && (
              <section className="rounded-panel bg-canary p-5 sm:p-7">
                <h2 className="title text-[21px]">Weekly rhythm</h2>
                <Rhythm
                  days={data.points.map((p) => ({
                    date: p.date,
                    value: p.net_sales_minor,
                    label: formatMoney(p.net_sales_minor, data.kpis.currency),
                  }))}
                />
              </section>
            )}
            <TopProducts products={data.products} currency={data.kpis.currency} />
          </div>
        </div>
      )}
    </>
  );
}
