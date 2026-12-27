"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  ArrowRight,
  Download,
  IndianRupee,
  Info,
  Package,
  RotateCcw,
  ShoppingBag,
  TrendingUp,
  Wallet,
} from "lucide-react";
import { API_BASE_URL, apiRequest } from "@/lib/api";

interface KpiResponse {
  data_version: number;
  currency: string;
  timezone: string;
  start: string;
  end_exclusive: string;
  coverage: string;
  refunds_available: boolean;
  metrics: {
    gross_sales_minor: number;
    discount_minor: number;
    refunded_minor: number;
    net_sales_minor: number;
    orders: number;
    aov_minor: number | null;
    units: number;
  };
  definitions: Record<string, string>;
}

interface TimeseriesPoint {
  date: string;
  gross_sales_minor: number;
  discount_minor: number;
  refunded_minor: number;
  net_sales_minor: number;
  orders: number;
  units: number;
  aov_minor: number | null;
  coverage_status: string;
}

interface RankedProduct {
  sku: string;
  name: string;
  category: string;
  net_sales_minor: number;
  gross_sales_minor: number;
  units: number;
  orders: number;
}

function formatMoney(minor: number | null, currency: string): string {
  if (minor === null) return "—";
  return `${currency} ${(minor / 100).toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

export default function DashboardPage() {
  const [token, setToken] = useState("");
  const [storeId, setStoreId] = useState("");
  const [start, setStart] = useState("2026-12-01");
  const [end, setEnd] = useState("2026-12-03");
  const [category, setCategory] = useState("all");

  const [kpis, setKpis] = useState<KpiResponse | null>(null);
  const [points, setPoints] = useState<TimeseriesPoint[]>([]);
  const [products, setProducts] = useState<RankedProduct[]>([]);
  const [categories, setCategories] = useState<string[]>([]);
  const [activeDefinition, setActiveDefinition] = useState<{ title: string; text: string } | null>(
    null
  );
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const loadDashboard = useCallback(
    async (t: string, s: string, st: string, en: string, cat: string) => {
      if (!t || !s) return;
      setError(null);
      setLoading(true);
      try {
        const qs = `start=${encodeURIComponent(st)}&end=${encodeURIComponent(en)}${
          cat !== "all" ? `&category=${encodeURIComponent(cat)}` : ""
        }`;
        const [kpiData, tsData, rankData] = await Promise.all([
          apiRequest<KpiResponse>(`/stores/${s}/kpis?${qs}`, t),
          apiRequest<{ points: TimeseriesPoint[] }>(`/stores/${s}/timeseries?${qs}`, t),
          apiRequest<{ items: RankedProduct[]; categories: string[] }>(
            `/stores/${s}/products/rank?${qs}`,
            t
          ),
        ]);
        setKpis(kpiData);
        setPoints(tsData.points);
        setProducts(rankData.items);
        setCategories(rankData.categories);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load dashboard.");
      } finally {
        setLoading(false);
      }
    },
    []
  );

  useEffect(() => {
    const t = window.localStorage.getItem("insightos_token") ?? "";
    const s = window.localStorage.getItem("insightos_store_id") ?? "";
    setToken(t);
    setStoreId(s);
    if (t && s) {
      loadDashboard(t, s, start, end, category);
    }
  }, [loadDashboard, start, end, category]);

  async function handleExportCsv() {
    if (!token || !storeId) return;
    const qs = `start=${encodeURIComponent(start)}&end=${encodeURIComponent(end)}${
      category !== "all" ? `&category=${encodeURIComponent(category)}` : ""
    }`;
    const res = await fetch(`${API_BASE_URL}/stores/${storeId}/exports?${qs}`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    if (!res.ok) {
      setError("Failed to export CSV.");
      return;
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `insightos_${start}_${end}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  const maxNet = Math.max(...points.map((p) => p.net_sales_minor), 1);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Analytics Dashboard</h1>
          {kpis && (
            <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-slate-500">
              <span className="rounded-md bg-slate-100 px-2 py-0.5 font-mono font-medium text-slate-700">
                v{kpis.data_version}
              </span>
              <span>Currency: {kpis.currency}</span>
              <span>•</span>
              <span>{kpis.timezone}</span>
              <span>•</span>
              <span
                className={`rounded-full px-2 py-0.5 font-medium ${
                  kpis.coverage === "complete"
                    ? "bg-emerald-50 text-emerald-700"
                    : "bg-amber-50 text-amber-700"
                }`}
              >
                {kpis.coverage} coverage
              </span>
              {!kpis.refunds_available && (
                <span className="rounded-full bg-amber-50 px-2 py-0.5 font-medium text-amber-700">
                  Refunds unavailable
                </span>
              )}
            </div>
          )}
        </div>

        <button
          type="button"
          disabled={!kpis}
          onClick={handleExportCsv}
          className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 shadow-xs transition-colors hover:bg-slate-50 disabled:opacity-50"
        >
          <Download className="h-4 w-4" />
          Export CSV
        </button>
      </div>

      {/* Filters */}
      <section className="flex flex-wrap items-end gap-4 rounded-2xl border border-slate-200/90 bg-white p-4 shadow-xs">
        <div>
          <label className="block text-xs font-medium text-slate-600">Start (inclusive)</label>
          <input
            type="date"
            value={start}
            onChange={(e) => setStart(e.target.value)}
            className="mt-1 rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
          />
        </div>
        <div>
          <label className="block text-xs font-medium text-slate-600">End (exclusive)</label>
          <input
            type="date"
            value={end}
            onChange={(e) => setEnd(e.target.value)}
            className="mt-1 rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
          />
        </div>
        <div>
          <label className="block text-xs font-medium text-slate-600">Category</label>
          <select
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            className="mt-1 rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
          >
            <option value="all">All Categories</option>
            {categories.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </div>
        <button
          type="button"
          onClick={() => loadDashboard(token, storeId, start, end, category)}
          disabled={loading || !token || !storeId}
          className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-slate-800 disabled:opacity-50"
        >
          {loading ? "Refreshing..." : "Apply Filters"}
        </button>
      </section>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          {error}
        </div>
      )}

      {!token || !storeId ? (
        <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center shadow-xs">
          <h2 className="text-lg font-semibold text-slate-900">No store connected yet</h2>
          <p className="mx-auto mt-2 max-w-md text-sm text-slate-600">
            Complete onboarding to authenticate, create your store, and load the verified demo
            dataset or upload your own CSVs.
          </p>
          <Link
            href="/onboarding"
            className="mt-5 inline-flex items-center gap-2 rounded-xl bg-emerald-700 px-5 py-2.5 text-sm font-medium text-white hover:bg-emerald-800"
          >
            Go to Onboarding
            <ArrowRight className="h-4 w-4" />
          </Link>
        </div>
      ) : (
        kpis && (
          <>
            {activeDefinition && (
              <div className="flex items-start justify-between gap-4 rounded-xl border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-900">
                <div className="flex items-start gap-2.5">
                  <Info className="mt-0.5 h-4 w-4 shrink-0 text-sky-600" />
                  <div>
                    <strong>{activeDefinition.title}:</strong> {activeDefinition.text}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setActiveDefinition(null)}
                  className="shrink-0 text-xs font-medium underline hover:text-sky-950"
                >
                  Close
                </button>
              </div>
            )}

            {/* KPI Cards */}
            <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {[
                {
                  key: "net_sales_minor",
                  title: kpis.refunds_available ? "Net Item Sales" : "Sales After Discounts",
                  value: formatMoney(kpis.metrics.net_sales_minor, kpis.currency),
                  icon: IndianRupee,
                  accent: "text-emerald-700 bg-emerald-50",
                },
                {
                  key: "gross_sales_minor",
                  title: "Gross Item Sales",
                  value: formatMoney(kpis.metrics.gross_sales_minor, kpis.currency),
                  icon: Wallet,
                  accent: "text-slate-700 bg-slate-100",
                },
                {
                  key: "orders",
                  title: "Eligible Orders",
                  value: kpis.metrics.orders.toLocaleString(),
                  icon: ShoppingBag,
                  accent: "text-sky-700 bg-sky-50",
                },
                {
                  key: "aov_minor",
                  title: "Average Order Value (AOV)",
                  value: formatMoney(kpis.metrics.aov_minor, kpis.currency),
                  icon: TrendingUp,
                  accent: "text-indigo-700 bg-indigo-50",
                },
                {
                  key: "units",
                  title: "Units Sold",
                  value: kpis.metrics.units.toLocaleString(),
                  icon: Package,
                  accent: "text-violet-700 bg-violet-50",
                },
                {
                  key: "refunded_minor",
                  title: "Recorded Refunds",
                  value: formatMoney(kpis.metrics.refunded_minor, kpis.currency),
                  icon: RotateCcw,
                  accent: "text-amber-700 bg-amber-50",
                },
              ].map(({ key, title, value, icon: Icon, accent }) => (
                <div
                  key={key}
                  className="rounded-2xl border border-slate-200/90 bg-white p-5 shadow-xs transition-all hover:border-slate-300 hover:shadow-sm"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2.5">
                      <span
                        className={`inline-flex h-8 w-8 items-center justify-center rounded-lg ${accent}`}
                      >
                        <Icon className="h-4 w-4" />
                      </span>
                      <span className="text-xs font-medium text-slate-500">{title}</span>
                    </div>
                    <button
                      type="button"
                      onClick={() =>
                        setActiveDefinition({
                          title,
                          text: kpis.definitions[key] ?? "",
                        })
                      }
                      className="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                      title="View metric definition"
                    >
                      <Info className="h-3.5 w-3.5" />
                    </button>
                  </div>
                  <div className="tabular-nums mt-4 text-2xl font-bold tracking-tight text-slate-900">
                    {value}
                  </div>
                </div>
              ))}
            </section>

            {/* Daily Trend */}
            <section className="rounded-2xl border border-slate-200/90 bg-white p-6 shadow-xs space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="font-semibold text-slate-900">Daily Net Sales Trend</h2>
                <span className="text-xs text-slate-500">{points.length} day(s)</span>
              </div>
              {points.length === 0 ? (
                <p className="text-sm text-slate-500">No data in the selected date range.</p>
              ) : (
                <div className="space-y-3">
                  {points.map((pt) => {
                    const widthPct = Math.max(2, Math.round((pt.net_sales_minor / maxNet) * 100));
                    return (
                      <div key={pt.date} className="grid grid-cols-12 items-center gap-3 text-xs">
                        <div className="col-span-3 font-mono text-slate-600 sm:col-span-2">
                          {pt.date}
                        </div>
                        <div className="col-span-5 sm:col-span-7">
                          <div className="h-6 w-full rounded-lg bg-slate-100 p-0.5">
                            <div
                              className="h-full rounded-md bg-gradient-to-r from-emerald-600 to-teal-500 transition-all duration-300"
                              style={{ width: `${widthPct}%` }}
                              title={`${pt.date}: ${formatMoney(pt.net_sales_minor, kpis.currency)}`}
                            />
                          </div>
                        </div>
                        <div className="tabular-nums col-span-4 text-right font-medium text-slate-900 sm:col-span-3">
                          {formatMoney(pt.net_sales_minor, kpis.currency)}{" "}
                          <span className="text-slate-400">({pt.orders})</span>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </section>

            {/* Top Products */}
            <section className="rounded-2xl border border-slate-200/90 bg-white p-6 shadow-xs space-y-4">
              <h2 className="font-semibold text-slate-900">Top Products</h2>
              {products.length === 0 ? (
                <p className="text-sm text-slate-500">No product sales in this period.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead className="border-b border-slate-200 text-xs font-medium tracking-wider text-slate-500 uppercase">
                      <tr>
                        <th className="py-2.5 pr-4">SKU</th>
                        <th className="py-2.5 pr-4">Product</th>
                        <th className="py-2.5 pr-4">Category</th>
                        <th className="py-2.5 pr-4 text-right">Units</th>
                        <th className="py-2.5 text-right">Net Sales</th>
                      </tr>
                    </thead>
                    <tbody>
                      {products.map((p) => (
                        <tr
                          key={p.sku}
                          className="border-b border-slate-100 transition-colors hover:bg-slate-50/80"
                        >
                          <td className="py-3 pr-4 font-mono text-xs text-slate-600">{p.sku}</td>
                          <td className="py-3 pr-4 font-medium text-slate-900">{p.name}</td>
                          <td className="py-3 pr-4">
                            <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs text-slate-600">
                              {p.category}
                            </span>
                          </td>
                          <td className="tabular-nums py-3 pr-4 text-right text-slate-700">
                            {p.units}
                          </td>
                          <td className="tabular-nums py-3 text-right font-semibold text-slate-900">
                            {formatMoney(p.net_sales_minor, kpis.currency)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          </>
        )
      )}
    </div>
  );
}
