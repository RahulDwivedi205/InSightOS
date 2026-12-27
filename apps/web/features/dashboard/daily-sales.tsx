"use client";

import { useEffect, useRef, useState } from "react";
import { DailyColumns } from "@/components/charts";
import { Panel } from "@/components/ui";
import { formatMoney, plural } from "@/lib/format";
import type { DayPoint } from "./types";

/** The chart and the table are one instrument: pointing at a day in either marks it in both. */
export function DailySales({ points, currency }: { points: DayPoint[]; currency: string }) {
  const [active, setActive] = useState<string | null>(null);
  const [fromChart, setFromChart] = useState(false);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const row = active && fromChart && box.current?.querySelector<HTMLElement>(`[data-day="${active}"]`);
    if (row && box.current) box.current.scrollTop = row.offsetTop - box.current.clientHeight / 2;
  }, [active, fromChart]);

  return (
    <Panel title="Daily net sales">
      {points.length === 0 ? (
        <p className="text-smoke">No data in the selected date range.</p>
      ) : (
        <div className="grid gap-x-10 gap-y-8 xl:grid-cols-[1fr_330px]">
          <div className="pt-6">
            <DailyColumns
              active={active}
              onActive={(date) => {
                setFromChart(true);
                setActive(date);
              }}
              data={points.map((p) => ({
                date: p.date,
                value: p.net_sales_minor / 100,
                label: formatMoney(p.net_sales_minor, currency),
                detail: plural(p.orders, "order"),
              }))}
            />
          </div>
          <div
            ref={box}
            className="relative max-h-[340px] overflow-y-auto pr-3"
            tabIndex={0}
            role="region"
            aria-label="Daily figures"
          >
            <table className="ledger text-[14px]">
              <thead className="sticky top-0 bg-white">
                <tr>
                  <th>Date</th>
                  <th className="text-right">Orders</th>
                  <th className="text-right">Net sales</th>
                </tr>
              </thead>
              <tbody onMouseLeave={() => setActive(null)}>
                {points.map((p) => (
                  <tr
                    key={p.date}
                    data-day={p.date}
                    onMouseEnter={() => {
                      setFromChart(false);
                      setActive(p.date);
                    }}
                    className={active === p.date ? "bg-canary-wash" : undefined}
                  >
                    <td className="whitespace-nowrap">{p.date}</td>
                    <td className="text-right">{p.orders}</td>
                    <td className="text-right font-semibold whitespace-nowrap">
                      {formatMoney(p.net_sales_minor, currency)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </Panel>
  );
}
