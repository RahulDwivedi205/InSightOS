/* Regression tests for the QA round of 2026-12-31 (one block per reported issue):
   1. Analytics tabs crashed after Overview (stale answer of another section rendered).
   2. An insight's "See the figures" link opened different numbers.
   3. The printable report mixed filtered and unfiltered figures.
   4. The forecast badge said "Calibrated" while no point had a calibrated interval.
   5. Date presets ended today, after the demo data stops.
   6. Guests saw write controls that could only fail. */

import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AlertCard } from "@/features/alerts/alert-card";
import { Analytics } from "@/features/analytics";
import { Report, reportChecks, type ReportData } from "@/features/analytics/report";
import { analyticsUrl, readAnalyticsUrl, sameSection } from "@/features/analytics/use-analytics";
import { isSectionData, tagSection } from "@/features/analytics/validate";
import { QuickRanges } from "@/features/dashboard/filter-bar";
import { DataImports } from "@/features/data";
import { ForecastPanel, Forecasts } from "@/features/forecasts";
import { calibrationOf, type ForecastRun } from "@/features/forecasts/types";
import { insightHref } from "@/features/intelligence/insights";
import { activePreset, historyNote, presetRange } from "@/lib/data-range";
import { saveStoreId, saveTokens } from "@/lib/session";

/* ---------------------------------------------------------------- fixtures ---------------- */

const LAST = "2026-12-27";
const RANGE = { first: "2025-12-28", last: LAST, data_version: 3, timezone: "Asia/Kolkata" };

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

function context(section: string, start = "2026-11-28", end = "2026-12-28") {
  return {
    section,
    currency: "INR",
    timezone: "Asia/Kolkata",
    data_version: 3,
    period: { start, end_exclusive: end, category: null, region: null },
    comparison: { start: "2026-10-29", end_exclusive: start },
    data_range: { first: RANGE.first, last: LAST },
    filters: { categories: ["Apparel", "Home"], regions: ["Delhi NCR", "Mumbai"] },
    available: { costs: true, regions: true, customers: true, inventory: true },
    limitations: [],
  };
}
const change = (pct: number, previous: number) => ({ previous, delta: 1, pct });
const TOTALS = {
  gross_sales_minor: 120000, discount_minor: 10000, refunded_minor: 5000, net_sales_minor: 105000,
  orders: 50, units: 80, aov_minor: 2100, units_per_order: 1.6, lines_per_order: 1.2, discount_rate: 0.08,
  refund_rate: 0.04, refunded_order_rate: 0.02, return_rate: 0.03, returned_units: 2, orders_placed: 55,
  canceled_orders: 5, cancellation_rate: 0.09, gross_profit_minor: 40000, gross_margin: 0.38, cost_coverage: 1,
  customers: 40, new_customers: 12, returning_customers: 28, repeat_purchase_rate: 0.3, identified_order_share: 0.95,
};
const category = (name: string, net: number) => ({
  category: name, net_sales_minor: net, share_of_net: 0.5, orders: 10, units: 12, refund_rate: 0.01,
  return_rate: 0.01, gross_margin: 0.4, previous_net_sales_minor: net - 100, growth_pct: 7.8,
});
const product = { sku: "SKU-1", name: "Linen shirt", category: "Apparel", net_sales_minor: 9000, units: 9, orders: 9,
  return_rate: 0, refunded_minor: 0, share_of_net: 0.1, gross_margin: 0.4, growth_pct: 5, previous_net_sales_minor: 8000,
  stock_on_hand: 4 };

const BODIES: Record<string, (start?: string, end?: string) => unknown> = {
  overview: (s, e) => ({ ...context("overview", s, e), metrics: TOTALS, changes: { net_sales_minor: change(7.8, 97400) }, retention_rate: 0.4 }),
  revenue: (s, e) => ({
    ...context("revenue", s, e),
    metrics: { net_sales_minor: 105000, gross_sales_minor: 120000, discount_minor: 10000, refunded_minor: 5000, orders: 50, units: 80, aov_minor: 2100 },
    changes: { net_sales_minor: change(7.8, 97400) },
    series: [{ period_start: "2026-12-01", gross_sales_minor: 1, discount_minor: 0, refunded_minor: 0, net_sales_minor: 105000, orders: 50, units: 80, aov_minor: 2100, new_customers: 3, gross_profit_minor: 1 }],
    previous_series: null,
    by_category: [category("Apparel", 60000), category("Home", 45000)],
    discount_impact: { discount_minor: 10000, discount_rate: 0.08, discounted_order_rate: 0.2 },
    refund_impact: { refunded_minor: 5000, refund_rate: 0.04, refunded_order_rate: 0.02, returned_units: 2, return_rate: 0.03 },
    profit: { gross_profit_minor: 40000, gross_margin: 0.38, cost_coverage: 1 },
  }),
  customers: (s, e) => ({
    ...context("customers", s, e),
    metrics: { customers: 40, new_customers: 12, returning_customers: 28, repeat_purchase_rate: 0.3, aov_minor: 2100, identified_order_share: 0.95 },
    changes: { new_customers: change(20, 10) },
    retention_rate: 0.4,
    acquisition: [],
    cohorts: { available: true, partial_last_month: false, cohorts: [{ cohort: "2026-11", customers: 10, retention: [1, 0.3] }] },
    value: { available: false },
    segments: [],
  }),
  products: (s, e) => ({
    ...context("products", s, e),
    table: { total: 1, offset: 0, limit: 25, items: [product] },
    by_category: [category("Apparel", 60000)],
    concentration: { selling_products: 10, top_20pct_products: 2, top_20pct_share: 0.5 },
    underperforming: [],
    highest_return_rates: [],
  }),
  orders: (s, e) => ({
    ...context("orders", s, e),
    metrics: { orders: 50, orders_placed: 55, canceled_orders: 5, cancellation_rate: 0.09, units_per_order: 1.6, lines_per_order: 1.2, refunded_order_rate: 0.02, aov_minor: 2100 },
    changes: { cancellation_rate: change(12.5, 0.08) },
    status: [{ status: "paid", orders: 50, share: 0.9 }],
    regions: [{ region: "Delhi NCR", net_sales_minor: 105000, share_of_net: 1, orders: 50, customers: 40, aov_minor: 2100, cancellation_rate: 0.09, refund_rate: 0.04 }],
    basket_sizes: [{ lines: "1", orders: 40, share: 0.8 }],
    series: [{ period_start: "2026-12-01", orders: 50, aov_minor: 2100 }],
  }),
};

/** A section's answer, as the API would send it for the requested dates. */
function sectionBody(url: string) {
  const section = /\/analytics\/([a-z]+)\?/.exec(url)![1];
  const q = new URL(url).searchParams;
  return BODIES[section](q.get("start") ?? undefined, q.get("end") ?? undefined);
}

let fetchMock: ReturnType<typeof vi.fn>;
/** Route fetches by path; `override` can answer (or hold) particular requests. */
function routeFetch(override?: (url: string) => Promise<Response> | Response | undefined, me: object = { id: "u", is_guest: false }) {
  fetchMock.mockImplementation(async (input: RequestInfo | URL) => {
    const url = String(input);
    const custom = override?.(url);
    if (custom) return custom;
    if (url.includes("/data-range")) return json(RANGE);
    if (url.includes("/auth/me")) return json({ email: null, display_name: null, email_verified: true, ...me });
    if (url.includes("/analytics/")) return json(sectionBody(url));
    return json({ detail: "not mocked" }, 404);
  });
}
const analyticsCalls = () =>
  fetchMock.mock.calls.map((c) => String(c[0])).filter((u) => u.includes("/analytics/"));

function deferred<T>() {
  let resolve!: (v: T) => void;
  const promise = new Promise<T>((r) => (resolve = r));
  return { promise, resolve };
}

beforeEach(() => {
  fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
  // A new token per test: the signed-in user is cached per token (lib/use-me.ts).
  saveTokens({ access_token: `tok-${Math.random()}`, refresh_token: "ref" });
  saveStoreId("s1");
  window.history.replaceState(null, "", "/analytics");
});
afterEach(() => vi.unstubAllGlobals());

const tab = (name: string) => screen.getByRole("button", { name });

/* ---------------------------------------------------------------- 1. analytics tabs -------- */

describe("1. Analytics tabs", () => {
  it("renders every tab after Overview has loaded, without a crash", async () => {
    routeFetch();
    const user = userEvent.setup();
    render(<Analytics />);
    expect(await screen.findByText("Quality of sales")).toBeInTheDocument();

    await user.click(tab("Revenue"));
    expect(await screen.findByText("Net sales in this period")).toBeInTheDocument();
    expect(screen.queryByText("Quality of sales")).not.toBeInTheDocument();

    await user.click(tab("Customers"));
    expect(await screen.findByText("Customers in this period")).toBeInTheDocument();

    await user.click(tab("Products"));
    expect(await screen.findByText("Concentration")).toBeInTheDocument();
    expect(screen.getByText("Linen shirt")).toBeInTheDocument();

    await user.click(tab("Orders"));
    expect(await screen.findByText("Products per order")).toBeInTheDocument();

    await user.click(tab("Overview"));
    expect(await screen.findByText("Quality of sales")).toBeInTheDocument();
  });

  it("shows a loading state, never the previous section's answer, while a tab loads", async () => {
    const revenue = deferred<Response>();
    routeFetch((url) => (url.includes("/analytics/revenue") ? revenue.promise : undefined));
    const user = userEvent.setup();
    render(<Analytics />);
    await screen.findByText("Quality of sales");

    await user.click(tab("Revenue"));
    expect(screen.getByRole("status")).toHaveTextContent("Loading the revenue figures");
    expect(screen.queryByText("Quality of sales")).not.toBeInTheDocument();

    await act(async () => revenue.resolve(json(sectionBody(analyticsCalls().at(-1)!))));
    expect(await screen.findByText("Net sales in this period")).toBeInTheDocument();
  });

  it("rapid tab switching shows only the last tab, even when earlier answers arrive later", async () => {
    const held: Record<string, ReturnType<typeof deferred<Response>>> = {
      revenue: deferred(), customers: deferred(), products: deferred(),
    };
    routeFetch((url) => {
      const s = /\/analytics\/([a-z]+)\?/.exec(url)?.[1];
      return s && held[s] ? held[s].promise : undefined;
    });
    const user = userEvent.setup();
    render(<Analytics />);
    await screen.findByText("Quality of sales");

    await user.click(tab("Revenue"));
    await user.click(tab("Customers"));
    await user.click(tab("Products"));
    const urlOf = (s: string) => analyticsCalls().find((u) => u.includes(`/analytics/${s}?`))!;

    await act(async () => held.products.resolve(json(sectionBody(urlOf("products")))));
    expect(await screen.findByText("Concentration")).toBeInTheDocument();
    // The stale answers land afterwards and must change nothing.
    await act(async () => {
      held.revenue.resolve(json(sectionBody(urlOf("revenue"))));
      held.customers.resolve(json(sectionBody(urlOf("customers"))));
    });
    expect(screen.getByText("Concentration")).toBeInTheDocument();
    expect(screen.queryByText("Net sales in this period")).not.toBeInTheDocument();
    expect(screen.queryByText("Customers in this period")).not.toBeInTheDocument();
    expect(tab("Products")).toHaveAttribute("aria-pressed", "true");
  });

  it("a failed request shows an error with a retry, and no figures from another section", async () => {
    let fail = true;
    routeFetch((url) =>
      url.includes("/analytics/revenue") && fail
        ? json({ code: "internal", message: "Database unavailable", request_id: "r" }, 500)
        : undefined
    );
    const user = userEvent.setup();
    render(<Analytics />);
    await screen.findByText("Quality of sales");

    await user.click(tab("Revenue"));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/Couldn.t load the revenue figures\. Database unavailable/);
    expect(screen.queryByText("Quality of sales")).not.toBeInTheDocument();
    expect(screen.queryByText("Net sales in this period")).not.toBeInTheDocument();

    fail = false;
    await user.click(within(alert).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Net sales in this period")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("an answer of the wrong shape is reported, not rendered", async () => {
    routeFetch((url) => (url.includes("/analytics/orders") ? json(sectionBody(url.replace("/orders?", "/overview?"))) : undefined));
    const user = userEvent.setup();
    render(<Analytics />);
    await screen.findByText("Quality of sales");
    await user.click(tab("Orders"));
    expect(await screen.findByRole("alert")).toHaveTextContent("unexpected format");
    expect(screen.queryByText("Quality of sales")).not.toBeInTheDocument();
  });

  it("validates each section's shape and its tag", () => {
    for (const s of ["overview", "revenue", "customers", "products", "orders"] as const) {
      expect(isSectionData(s, BODIES[s]())).toBe(true);
    }
    expect(isSectionData("revenue", BODIES.overview())).toBe(false);
    expect(isSectionData("revenue", { ...(BODIES.revenue() as object), section: "overview" })).toBe(false);
    expect(() => tagSection("products", BODIES.orders())).toThrow(/product figures/);
    expect(sameSection("t|/stores/s/analytics/revenue?a=1", "t|/stores/s/analytics/revenue?a=2")).toBe(true);
    expect(sameSection("t|/stores/s/analytics/overview?a=1", "t|/stores/s/analytics/revenue?a=1")).toBe(false);
  });
});

/* ---------------------------------------------------------------- 2. insight links --------- */

describe("2. Insight links reproduce the insight's figures", () => {
  const evidence = { screen: "analytics/revenue", start: "2026-11-30", end: "2026-12-28", compare: "previous" };

  it("carries section, period, comparison and filters", () => {
    expect(insightHref(evidence)).toBe("/analytics?section=revenue&start=2026-11-30&end=2026-12-28&compare=previous");
    expect(insightHref({ ...evidence, focus: "Apparel", category: "Apparel" })).toContain("category=Apparel");
    expect(insightHref({ screen: "customers", filter: "at_risk" })).toBe("/customers");
    expect(insightHref({})).toBeUndefined();
  });

  it("the analytics screen opens on exactly those figures and keeps them in the address", async () => {
    routeFetch();
    window.history.replaceState(null, "", insightHref(evidence)!);
    render(<Analytics />);
    expect(await screen.findByText("Net sales in this period")).toBeInTheDocument();
    const call = new URL(analyticsCalls()[0]);
    expect(call.pathname).toMatch(/\/analytics\/revenue$/);
    expect(call.searchParams.get("start")).toBe("2026-11-30");
    expect(call.searchParams.get("end")).toBe("2026-12-28");
    expect(call.searchParams.get("compare")).toBe("previous");
    expect(screen.getByText("+7.8%", { selector: "span" })).toBeInTheDocument();
    // Never replaced by the default 30-day range once the store's dates arrive.
    await waitFor(() => expect(fetchMock.mock.calls.some((c) => String(c[0]).includes("/data-range"))).toBe(true));
    expect(analyticsCalls().every((u) => u.includes("start=2026-11-30"))).toBe(true);
    // A refresh reads the same address back.
    const kept = readAnalyticsUrl(window.location.search);
    expect(kept).toMatchObject({ section: "revenue", filters: { start: "2026-11-30", end: "2026-12-28", compare: "previous" } });
  });

  it("round-trips filters through the address", () => {
    const f = { start: "2026-12-01", end: "2026-12-08", category: "Apparel", region: "Delhi NCR", compare: "yoy" as const, granularity: "week" as const };
    const back = readAnalyticsUrl(`?${analyticsUrl("products", f, { sort: "refunded", descending: false }, "Apparel")}`);
    expect(back).toEqual({ section: "products", filters: f, sort: "refunded", descending: false, focus: "Apparel" });
    expect(readAnalyticsUrl("?section=bogus&start=2026-12-09&end=2026-12-01").section).toBe("overview");
    expect(readAnalyticsUrl("?start=2026-12-09&end=2026-12-01").filters.start).toBeUndefined();
  });
});

/* ---------------------------------------------------------------- 3. printable report ------ */

function reportData(): ReportData {
  const scoped = (b: object) => ({ ...b, period: { start: "2026-11-28", end_exclusive: "2026-12-28", category: "Apparel", region: "Delhi NCR" } });
  const rev = BODIES.revenue() as ReportData["revenue"];
  return {
    overview: scoped({ ...(BODIES.overview() as object), metrics: { ...TOTALS, net_sales_minor: 16825410 } }) as ReportData["overview"],
    revenue: scoped({
      ...rev,
      series: [{ ...rev.series[0], net_sales_minor: 16825410 }],
      by_category: [{ ...category("Apparel", 16825410), share_of_net: 0.0792 }],
    }) as ReportData["revenue"],
    products: BODIES.products() as ReportData["products"],
    orders: scoped({ ...(BODIES.orders() as object), regions: [{ region: "Delhi NCR", net_sales_minor: 16825410, share_of_net: 0.21, orders: 50, customers: 40, aov_minor: 2100, cancellation_rate: 0.09, refund_rate: 0.04 }] }) as ReportData["orders"],
  };
}

describe("3. Printable report", () => {
  it("filtered breakdowns add up to the filtered net sales", () => {
    const checks = reportChecks(reportData());
    expect(checks.categoryTotal).toBe(16825410);
    expect(checks.monthTotal).toBe(16825410);
    expect(checks.noRegion).toBe(0);
    expect(checks.problems).toEqual([]);
  });

  it("flags a breakdown that does not add up instead of printing it silently", () => {
    const d = reportData();
    d.revenue.by_category = [category("Apparel", 16825410), category("Home", 195668586)];
    expect(reportChecks(d).problems[0]).toMatch(/Categories total INR [\d,]+,939\.96 against net sales of INR 1,?68,254\.10/);
  });

  it("shows the active filters and labels the one broader comparison", async () => {
    const d = reportData();
    routeFetch((url) => {
      const s = /\/analytics\/([a-z]+)\?/.exec(url)?.[1] as keyof ReportData | undefined;
      return s ? json(d[s]) : undefined;
    });
    window.history.replaceState(null, "", "/report?start=2026-11-28&end=2026-12-28&category=Apparel&region=Delhi+NCR");
    render(<Report />);
    expect(await screen.findByText(/category Apparel, region Delhi NCR/)).toBeInTheDocument();
    expect(screen.getByText("Share of all categories")).toBeInTheDocument();
    expect(screen.getByText(/compares Apparel with all categories in Delhi NCR/)).toBeInTheDocument();
    expect(screen.getByText("Share of all regions")).toBeInTheDocument();
    expect(screen.queryByText(/don.t add up/)).not.toBeInTheDocument();
    for (const url of analyticsCalls()) {
      expect(url).toContain("category=Apparel");
      expect(url).toContain("region=Delhi+NCR");
    }
  });
});

/* ---------------------------------------------------------------- 4. forecast calibration -- */

const point = (d: string, band: boolean) => ({
  forecast_date: d, point_units: 10, lower_units: band ? 7 : null, upper_units: band ? 13 : null,
});
function run(eligible: boolean, calibrated: boolean, band: boolean, days = 14): ForecastRun {
  return {
    run_id: "r1", algorithm: "ets_weekly", cutoff_date: LAST, created_at: "2026-12-28T01:00:00Z", data_version: 3,
    metrics: { eligible, calibrated_80_interval: calibrated, horizon_days: days },
    points: Array.from({ length: days }, (_, i) => point(`2026-12-${String(28 + (i % 3)).padStart(2, "0")}`, band)),
  };
}

describe("4. Forecast calibration", () => {
  it("keeps eligibility and calibration apart", () => {
    expect(calibrationOf(run(true, false, false))).toBe("uncalibrated");
    expect(calibrationOf(run(true, true, true))).toBe("calibrated");
    expect(calibrationOf(run(true, true, false))).toBe("uncalibrated"); // flag without bounds
    expect(calibrationOf(run(false, false, true))).toBe("uncalibrated"); // bounds without the flag
    expect(calibrationOf({ ...run(false, false, false), points: [] })).toBe("none");
  });

  it("an eligible model without intervals never says Calibrated", () => {
    render(<ForecastPanel run={run(true, false, false)} />);
    expect(screen.getByText("Eligible model")).toBeInTheDocument();
    expect(screen.getByText("No calibrated interval")).toBeInTheDocument();
    expect(screen.queryByText(/Eligible \(Calibrated\)/)).not.toBeInTheDocument();
    expect(screen.getAllByText("Not calibrated")).toHaveLength(14);
  });

  it("a calibrated run shows its bands and says so", () => {
    render(<ForecastPanel run={run(true, true, true, 7)} />);
    expect(screen.getByText("80% interval calibrated")).toBeInTheDocument();
    expect(screen.getAllByText("7 – 13")).toHaveLength(7);
    expect(screen.getByText(/Saved run: 7-day horizon, history up to 2026-12-27/)).toBeInTheDocument();
  });
});

/* ---------------------------------------------------------------- 5. date presets ---------- */

describe("5. Date presets anchor on the latest order date", () => {
  it("builds complete 7, 30 and 90-day periods ending on the last day with orders", () => {
    expect(presetRange(7, LAST)).toEqual({ start: "2026-12-21", end: "2026-12-28" });
    expect(presetRange(30, LAST)).toEqual({ start: "2026-11-28", end: "2026-12-28" });
    expect(presetRange(90, LAST)).toEqual({ start: "2026-09-29", end: "2026-12-28" });
    expect(activePreset("2026-12-21", "2026-12-28", LAST)).toBe(7);
    expect(historyNote("2026-09-29", { first: "2026-11-01", last: LAST })).toMatch(/Orders start on 2026-11-01/);
    expect(historyNote("2026-12-01", { first: "2026-11-01", last: LAST })).toBeNull();
  });

  it("quick range buttons use those periods", async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(<QuickRanges start="2026-11-28" end="2026-12-28" first={RANGE.first} last={LAST} onChange={onChange} />);
    expect(screen.getByRole("button", { name: "30 days" })).toHaveAttribute("aria-pressed", "true");
    await user.click(screen.getByRole("button", { name: "7 days" }));
    expect(onChange).toHaveBeenCalledWith({ start: "2026-12-21", end: "2026-12-28" });
    expect(screen.queryByRole("button", { name: "Demo days" })).not.toBeInTheDocument();
  });

  it("analytics opens on the last 30 days of data, not on today", async () => {
    routeFetch();
    render(<Analytics />);
    await screen.findByText("Quality of sales");
    const first = new URL(analyticsCalls()[0]).searchParams;
    expect([first.get("start"), first.get("end")]).toEqual(["2026-11-28", "2026-12-28"]);
    expect(screen.getByRole("button", { name: "30 days" })).toHaveAttribute("aria-pressed", "true");
  });
});

/* ---------------------------------------------------------------- 6. guests ---------------- */

describe("6. Guest visitors get read-only screens", () => {
  const guest = { id: "g", is_guest: true, guest_expires_at: "2026-12-31T23:00:00Z" };

  it("forecasts: the precomputed run, no generate button, an explanation", async () => {
    routeFetch((url) => (url.includes("/forecasts?") ? json(run(true, false, false)) : undefined), guest);
    render(<Forecasts />);
    expect(await screen.findByText(/New forecasts can.t be trained in the demo/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Generate Forecast/ })).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/Horizon/)).not.toBeInTheDocument();
    expect(await screen.findByText(/Saved run: 14-day horizon/)).toBeInTheDocument();
    expect(fetchMock.mock.calls.some((c) => (c[1] as RequestInit | undefined)?.method === "POST")).toBe(false);
  });

  it("forecasts for a member: the picked horizon is told apart from the saved run", async () => {
    routeFetch((url) => (url.includes("/forecasts?") ? json(run(true, false, false)) : undefined));
    const user = userEvent.setup();
    render(<Forecasts />);
    await screen.findByText(/Saved run: 14-day horizon/);
    await user.selectOptions(screen.getByLabelText("Horizon for a new forecast"), "7");
    expect(screen.getByText(/You picked 7 days: that applies to the next forecast you generate/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Generate Forecast" })).toBeEnabled();
  });

  it("data imports: no upload form for a guest", async () => {
    routeFetch((url) => (url.includes("/imports") ? json({ items: [], next_cursor: null }) : undefined), guest);
    render(<DataImports />);
    expect(await screen.findByText(/The live demo is read-only/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /upload|check files/i })).not.toBeInTheDocument();
  });

  it("alerts: no acknowledge or dismiss without a handler", () => {
    const alert = {
      id: "a1", metric: "net_sales_minor", scope_type: "store", scope_key: "all", event_date: "2026-12-20",
      observed: 10, expected: 20, score: 4, severity: "high", status: "open", evidence: {},
    };
    // @ts-expect-error a minimal alert: only the fields the card reads
    render(<ul><AlertCard alert={alert} located={false} busy={false} /></ul>);
    expect(screen.queryByRole("button", { name: "Acknowledge" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Dismiss" })).not.toBeInTheDocument();
  });
});
