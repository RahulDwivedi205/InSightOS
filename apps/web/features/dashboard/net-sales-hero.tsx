import { Waterfall } from "@/components/charts";
import { HeatField } from "@/components/graphics/heat-field";
import { CountUp } from "@/components/ui";
import { formatAmount, formatMoney } from "@/lib/format";
import { Defined } from "./definition-button";
import type { DashboardData } from "./types";

/** Net sales over a heat ridge drawn from the same days, with the sum printed beside it. */
export function NetSalesHero({ kpis, points }: DashboardData) {
  const { metrics, currency, definitions, refunds_available } = kpis;
  const netTitle = refunds_available ? "Net Item Sales" : "Sales After Discounts";
  return (
    <section aria-label="Key figures" className="relative grid lg:grid-cols-[1fr_390px] lg:pb-14">
      <div className="relative min-h-[400px] rounded-panel lg:col-span-2 lg:col-start-1 lg:row-start-1">
        <HeatField values={points.map((p) => p.net_sales_minor)} className="rounded-panel" />
        <div className="relative flex min-h-[400px] flex-col justify-between p-6 pb-14 sm:p-9 sm:pb-14 lg:max-w-[calc(100%-400px)] lg:pb-9">
          <h2 className="text-[17px] font-semibold">
            <Defined title={netTitle} definition={definitions.net_sales_minor} />
          </h2>
          <div>
            <div className="text-[20px] font-semibold">{currency}</div>
            <div className="figure text-[clamp(46px,7.4vw,112px)] tracking-[-0.055em]">
              <CountUp value={metrics.net_sales_minor} format={formatAmount} />
            </div>
          </div>
          <dl className="mt-10 grid grid-cols-3 gap-4 border-t-2 border-ink pt-4">
            {[
              { key: "orders", title: "Eligible Orders", value: metrics.orders.toLocaleString() },
              { key: "units", title: "Units Sold", value: metrics.units.toLocaleString() },
              { key: "aov_minor", title: "Average Order Value", value: metrics.aov_minor === null ? "—" : formatAmount(metrics.aov_minor) },
            ].map((f) => (
              <div key={f.key} className="flex flex-col justify-between">
                <dt className="text-[13px] leading-tight font-semibold sm:text-[14px]">
                  <Defined title={f.title} definition={definitions[f.key]} />
                </dt>
                <dd className="figure mt-2 text-[clamp(20px,2.4vw,32px)]">{f.value}</dd>
              </div>
            ))}
          </dl>
        </div>
      </div>
      <div className="receipt anim-print relative z-10 mx-4 -mt-6 self-start bg-white px-6 pt-6 lg:col-start-2 lg:row-start-1 lg:mx-0 lg:mt-9 lg:mr-9 lg:-mb-14 lg:rotate-[1.6deg]">
        <p className="mb-5 font-mono text-[13px]">
          {kpis.start} to {kpis.end_exclusive}, {currency}
        </p>
        <Waterfall
          steps={[
            { key: "gross", kind: "total", label: <Defined title="Gross Item Sales" definition={definitions.gross_sales_minor} />, value: metrics.gross_sales_minor, text: formatAmount(metrics.gross_sales_minor) },
            { key: "discount", kind: "minus", label: <Defined title="Discounts" definition={definitions.discount_minor} />, value: metrics.discount_minor, text: formatAmount(metrics.discount_minor) },
            { key: "refund", kind: "minus", label: <Defined title="Recorded Refunds" definition={definitions.refunded_minor} />, value: metrics.refunded_minor, text: formatAmount(metrics.refunded_minor) },
            { key: "net", kind: "total", strong: true, label: refunds_available ? "Net" : "After discounts", value: metrics.net_sales_minor, text: formatAmount(metrics.net_sales_minor) },
          ]}
        />
        <p className="sr-only">Net: {formatMoney(metrics.net_sales_minor, currency)}</p>
      </div>
    </section>
  );
}
