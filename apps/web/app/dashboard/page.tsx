"use client";

import { useCallback, useEffect, useState } from "react";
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
    <div className="space-y-8">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Analytics Dashboard</h1>
          {kpis && (
            <p className="mt-1 text-xs text-slate-500">
              Data version v{kpis.data_version} • Currency: {kpis.currency} • Timezone:{" "}
              {kpis.timezone} • Coverage: <strong>{kpis.coverage}</strong>
              {!kpis.refunds_available && " • Refunds unavailable (showing sales after discounts)"}
            </p>
          )}
        </div>

        <button
          type="button"
          disabled={!kpis}
          onClick={handleExportCsv}
          className="rounded-md border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
        >
          Export CSV
        </button>
      </div>

      {/* Filters */}
      <section className="flex flex-wrap items-end gap-4 rounded-xl border border-slate-200 bg-white p-4">
        <div>
          <label className="block text-xs font-medium text-slate-600">Start (inclusive)</label>
          <input
            type="date"
            value={start}
            onChange={(e) => setStart(e.target.value)}
            className="mt-1 rounded-md border border-slate-300 px-3 py-1.5 text-sm"
          />
        </div>
        <div>
          <label className="block text-xs font-medium text-slate-600">End (exclusive)</label>
          <input
            type="date"
            value={end}
            onChange={(e) => setEnd(e.target.value)}
            className="mt-1 rounded-md border border-slate-300 px-3 py-1.5 text-sm"
          />
        </div>
        <div>
          <label className="block text-xs font-medium text-slate-600">Category</label>
          <select
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            className="mt-1 rounded-md border border-slate-300 px-3 py-1.5 text-sm"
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
          className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
        >
          {loading ? "Loading..." : "Apply"}
        </button>
      </section>

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          {error}
        </div>
      )}

      {!token || !storeId ? (
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-sm text-slate-600">
          Complete <strong>Onboarding</strong> and load a store first to view dashboard metrics.
        </div>
      ) : (
        kpis && (
          <>
            {activeDefinition && (
              <div className="flex items-start justify-between rounded-lg border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-900">
                <div>
                  <strong>{activeDefinition.title}:</strong> {activeDefinition.text}
                </div>
                <button
                  type="button"
                  onClick={() => setActiveDefinition(null)}
                  className="ml-4 text-xs font-medium underline"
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
                },
                {
                  key: "gross_sales_minor",
                  title: "Gross Item Sales",
                  value: formatMoney(kpis.metrics.gross_sales_minor, kpis.currency),
                },
                {
                  key: "orders",
                  title: "Eligible Orders",
                  value: kpis.metrics.orders.toLocaleString(),
                },
                {
                  key: "aov_minor",
                  title: "Average Order Value (AOV)",
                  value: formatMoney(kpis.metrics.aov_minor, kpis.currency),
                },
                {
                  key: "units",
                  title: "Units Sold",
                  value: kpis.metrics.units.toLocaleString(),
                },
                {
                  key: "refunded_minor",
                  title: "Recorded Refunds",
                  value: formatMoney(kpis.metrics.refunded_minor, kpis.currency),
                },
              ].map((card) => (
                <div
                  key={card.key}
                  className="rounded-xl border border-slate-200 bg-white p-5 space-y-2"
                >
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-medium text-slate-500">{card.title}</span>
                    <button
                      type="button"
                      onClick={() =>
                        setActiveDefinition({
                          title: card.title,
                          text: kpis.definitions[card.key] ?? "",
                        })
                      }
                      className="text-xs text-slate-400 hover:text-slate-700 underline"
                    >
                      Definition
                    </button>
                  </div>
                  <div className="text-2xl font-bold text-slate-900">{card.value}</div>
                </div>
              ))}
            </section>

            {/* Daily Trend */}
            <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
              <h2 className="font-semibold text-slate-900">Daily Net Sales Trend</h2>
              {points.length === 0 ? (
                <p className="text-sm text-slate-500">No data in the selected date range.</p>
              ) : (
                <div className="space-y-3">
                  {points.map((pt) => {
                    const widthPct = Math.max(2, Math.round((pt.net_sales_minor / maxNet) * 100));
                    return (
                      <div key={pt.date} className="grid grid-cols-12 items-center gap-3 text-xs">
                        <div className="col-span-3 sm:col-span-2 font-mono text-slate-600">
                          {pt.date}
                        </div>
                        <div className="col-span-5 sm:col-span-7">
                          <div
                            className="h-5 rounded bg-emerald-600"
                            style={{ width: `${widthPct}%` }}
                          />
                        </div>
                        <div className="col-span-4 sm:col-span-3 text-right font-medium text-slate-900">
                          {formatMoney(pt.net_sales_minor, kpis.currency)} ({pt.orders} ord)
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </section>

            {/* Top Products */}
            <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
              <h2 className="font-semibold text-slate-900">Top Products</h2>
              {products.length === 0 ? (
                <p className="text-sm text-slate-500">No product sales in this period.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead className="border-b border-slate-200 text-xs text-slate-500">
                      <tr>
                        <th className="py-2 pr-4">SKU</th>
                        <th className="py-2 pr-4">Product</th>
                        <th className="py-2 pr-4">Category</th>
                        <th className="py-2 pr-4 text-right">Units</th>
                        <th className="py-2 text-right">Net Sales</th>
                      </tr>
                    </thead>
                    <tbody>
                      {products.map((p) => (
                        <tr key={p.sku} className="border-b border-slate-100">
                          <td className="py-2 pr-4 font-mono text-xs">{p.sku}</td>
                          <td className="py-2 pr-4 font-medium">{p.name}</td>
                          <td className="py-2 pr-4 text-slate-600">{p.category}</td>
                          <td className="py-2 pr-4 text-right">{p.units}</td>
                          <td className="py-2 text-right font-medium">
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
