import Link from "next/link";
import { fetchApiHealth } from "@/lib/api";

const MODULES = [
  {
    title: "1. Onboarding & Store Setup",
    href: "/onboarding",
    description: "Create your workspace, configure reporting timezone & currency, or load the demo dataset.",
  },
  {
    title: "2. CSV Ingestion & Validation",
    href: "/data",
    description: "Upload orders, items, products, and refunds with field mapping, error reports, and idempotent commits.",
  },
  {
    title: "3. Trusted KPI Dashboard",
    href: "/dashboard",
    description: "Explore gross/net item sales, eligible orders, AOV, units sold, and top products with clear definitions.",
  },
  {
    title: "4. Demand Forecasts",
    href: "/forecasts",
    description: "7, 14, and 30-day SKU & category demand forecasts with 80% calibrated intervals and baseline benchmarks.",
  },
  {
    title: "5. Anomaly Alerts",
    href: "/alerts",
    description: "Detect unusual daily sales spikes or drops with expected baselines and supporting breakdowns.",
  },
  {
    title: "6. Grounded AI Analyst",
    href: "/analyst",
    description: "Ask business questions without SQL—every number is backed by read-only tool traces and evidence cards.",
  },
];

export default async function HomePage() {
  const health = await fetchApiHealth();

  return (
    <div className="space-y-8">
      <section className="rounded-xl border border-slate-200 bg-white p-8 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="max-w-2xl space-y-3">
            <p className="text-xs font-semibold tracking-wider text-emerald-700 uppercase">
              E-Commerce Decision Support
            </p>
            <h1 className="text-3xl font-bold tracking-tight text-slate-900">
              Turn merchant transaction data into trustworthy decisions.
            </h1>
            <p className="text-slate-600">
              Upload a CSV, verify your metrics, spot unusual sales movements, forecast demand, and
              ask questions backed by verifiable evidence.
            </p>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3 text-sm">
            <div className="font-medium text-slate-700">API Status</div>
            {health ? (
              <div className="mt-1 flex items-center gap-2 text-emerald-700">
                <span className="h-2 w-2 rounded-full bg-emerald-500" />
                <span>Connected ({health.status})</span>
              </div>
            ) : (
              <div className="mt-1 flex items-center gap-2 text-amber-700">
                <span className="h-2 w-2 rounded-full bg-amber-500" />
                <span>API offline (start FastAPI on :8000)</span>
              </div>
            )}
          </div>
        </div>
      </section>

      <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {MODULES.map((mod) => (
          <Link
            key={mod.href}
            href={mod.href}
            className="group rounded-xl border border-slate-200 bg-white p-6 transition-all hover:border-slate-300 hover:shadow-sm"
          >
            <h2 className="font-semibold text-slate-900 group-hover:text-emerald-700">
              {mod.title}
            </h2>
            <p className="mt-2 text-sm text-slate-600">{mod.description}</p>
          </Link>
        ))}
      </section>
    </div>
  );
}
