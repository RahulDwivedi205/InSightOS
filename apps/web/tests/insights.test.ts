import { describe, expect, it } from "vitest";
import { findInsights } from "@/features/dashboard/insights";
import type { DashboardData, DayPoint, Metrics, RankedProduct } from "@/features/dashboard/types";
import { addDays, formatMoney } from "@/lib/format";

const metrics = (over: Partial<Metrics> = {}): Metrics => ({
  gross_sales_minor: 0,
  discount_minor: 0,
  refunded_minor: 0,
  net_sales_minor: 0,
  orders: 0,
  aov_minor: null,
  units: 0,
  ...over,
});

const day = (date: string, net: number): DayPoint => ({
  ...metrics({ net_sales_minor: net }),
  date,
  coverage_status: "complete",
});

const product = (name: string, net: number): RankedProduct => ({
  sku: name.toUpperCase(),
  name,
  category: "Tea",
  net_sales_minor: net,
  gross_sales_minor: net,
  units: 1,
  orders: 1,
});

function dashboard(points: DayPoint[], products: RankedProduct[], totals: Partial<Metrics> = {}): DashboardData {
  const net = points.reduce((t, p) => t + p.net_sales_minor, 0);
  return {
    kpis: {
      data_version: 1,
      currency: "INR",
      timezone: "Asia/Kolkata",
      start: points[0]?.date ?? "2026-01-01",
      end_exclusive: "2026-02-01",
      coverage: "complete",
      refunds_available: true,
      metrics: metrics({ net_sales_minor: net, gross_sales_minor: net, ...totals }),
      definitions: {},
    },
    points,
    products,
    categories: ["Tea"],
  };
}

describe("findInsights", () => {
  it("finds nothing without sales", () => {
    expect(findInsights(dashboard([day("2026-01-05", 0), day("2026-01-06", 0)], []))).toEqual([]);
  });

  it("names the best day and the top product's share of net sales", () => {
    const data = dashboard(
      [day("2026-01-05", 10000), day("2026-01-06", 30000), day("2026-01-07", 10000)],
      [product("Masala chai", 25000), product("Green tea", 5000)]
    );
    const found = findInsights(data);
    expect(found.map((i) => i.key)).toEqual(["best-day", "top-product"]);
    expect(found[0]).toEqual({
      key: "best-day",
      figure: "06 Jan",
      text: `was the best day, with ${formatMoney(30000, "INR")} net.`,
    });
    expect(found[1]).toMatchObject({ figure: "50%", text: "of net sales came from Masala chai." });
  });

  it("needs at least two products before calling one the top seller", () => {
    const data = dashboard([day("2026-01-05", 100), day("2026-01-06", 200)], [product("Only one", 300)]);
    expect(findInsights(data).map((i) => i.key)).not.toContain("top-product");
  });

  it("finds the strongest weekday once there are two weeks of days", () => {
    // 2026-01-05 is a Monday; make Saturdays clearly the best.
    const points = Array.from({ length: 14 }, (_, i) => {
      const date = addDays("2026-01-05", i);
      return day(date, i % 7 === 5 ? 50000 : 10000);
    });
    const weekday = findInsights(dashboard(points, [])).find((i) => i.key === "weekday");
    expect(weekday).toEqual({
      key: "weekday",
      figure: "Saturdays",
      text: `sell the most, averaging ${formatMoney(50000, "INR")}.`,
    });
  });

  it("reports the share of gross given back as discounts and refunds", () => {
    const data = dashboard([day("2026-01-05", 9000)], [], {
      gross_sales_minor: 10000,
      discount_minor: 500,
      refunded_minor: 500,
    });
    expect(findInsights(data)).toEqual([
      { key: "given-back", figure: "10.0%", text: "of gross went to discounts and refunds." },
    ]);
  });

  it("returns at most three insights", () => {
    const points = Array.from({ length: 14 }, (_, i) => day(addDays("2026-01-05", i), 1000 + i));
    const data = dashboard(points, [product("A", 5000), product("B", 1000)], {
      gross_sales_minor: 20000,
      discount_minor: 1000,
    });
    const found = findInsights(data);
    expect(found).toHaveLength(3);
    expect(found.map((i) => i.key)).toEqual(["best-day", "top-product", "weekday"]);
  });
});
