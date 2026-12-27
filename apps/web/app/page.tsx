import Link from "next/link";
import {
  Activity,
  ArrowRight,
  BarChart3,
  Bot,
  CheckCircle2,
  Database,
  Lock,
  ShieldCheck,
  TrendingUp,
} from "lucide-react";
import { fetchApiHealth } from "@/lib/api";

const CAPABILITIES = [
  {
    icon: Database,
    title: "Validated CSV Ingestion",
    description:
      "Upload orders, items, products, and refunds with row-level error reporting, exact minor-unit parsing, and idempotent commits.",
  },
  {
    icon: BarChart3,
    title: "Auditable KPI Analytics",
    description:
      "Gross sales, discounts, refunds, net sales, orders, and AOV computed in your store timezone with explicit formula definitions.",
  },
  {
    icon: TrendingUp,
    title: "Demand Forecasting",
    description:
      "7, 14, and 30-day SKU and category forecasts with walk-forward WAPE evaluation, calibrated 80% intervals, and automatic fallbacks.",
  },
  {
    icon: Activity,
    title: "Robust Anomaly Detection",
    description:
      "Same-weekday median/MAD scoring flags unusual daily sales and unit movements with severity levels and SKU contributor evidence.",
  },
  {
    icon: Bot,
    title: "Grounded AI Analyst",
    description:
      "Ask natural-language business questions answered strictly via read-only metric tools with query IDs and structured evidence cards.",
  },
  {
    icon: ShieldCheck,
    title: "Multi-Tenant Security",
    description:
      "PostgreSQL Row-Level Security (RLS) on all 17 tenant-scoped tables, role-based access control, and audited data deletion.",
  },
];

const WORKFLOW_STEPS = [
  { step: "01", label: "Upload CSVs", detail: "orders, items, products, refunds" },
  { step: "02", label: "Verify Metrics", detail: "Exact Decimal & timezone rules" },
  { step: "03", label: "Forecast & Alert", detail: "Walk-forward ML & MAD baselines" },
  { step: "04", label: "Ask Analyst", detail: "Cited tools, zero hallucinated SQL" },
];

export default async function HomePage() {
  const health = await fetchApiHealth();

  return (
    <div className="divide-y divide-zinc-200/80">
      {/* Hero */}
      <section className="mx-auto max-w-6xl px-4 py-16 sm:px-6 sm:py-24">
        <div className="mx-auto max-w-3xl text-center">
          <div className="inline-flex items-center gap-2 rounded-full border border-zinc-200 bg-white px-3 py-1 text-xs font-medium text-zinc-600 shadow-xs">
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                health ? "bg-emerald-500" : "bg-amber-500"
              }`}
            />
            {health ? "API connected & ready" : "Decision-support platform for merchants"}
          </div>

          <h1 className="mt-6 text-4xl font-semibold tracking-tight text-zinc-950 sm:text-5xl sm:leading-[1.1]">
            Turn transaction data into{" "}
            <span className="text-emerald-700">trustworthy decisions</span>
          </h1>

          <p className="mx-auto mt-5 max-w-2xl text-base leading-relaxed text-zinc-600 sm:text-lg">
            InsightOS transforms e-commerce CSV exports into verified KPI dashboards, demand
            forecasts, anomaly alerts, and an AI analyst where every number is backed by read-only
            evidence.
          </p>

          <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
            <Link
              href="/onboarding"
              className="inline-flex items-center gap-2 rounded-xl bg-zinc-900 px-5 py-2.5 text-sm font-medium text-white shadow-xs transition-colors hover:bg-zinc-800"
            >
              Get Started
              <ArrowRight className="h-4 w-4" />
            </Link>
            <Link
              href="/dashboard"
              className="inline-flex items-center gap-2 rounded-xl border border-zinc-200 bg-white px-5 py-2.5 text-sm font-medium text-zinc-800 shadow-xs transition-colors hover:bg-zinc-50"
            >
              Open Dashboard
            </Link>
          </div>
        </div>

        {/* Structural Product Preview (no fabricated numbers) */}
        <div className="mx-auto mt-14 max-w-4xl overflow-hidden rounded-2xl border border-zinc-200 bg-white shadow-[0_12px_40px_rgba(0,0,0,0.06)]">
          <div className="flex items-center justify-between border-b border-zinc-200 bg-zinc-50/80 px-4 py-2.5">
            <div className="flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-full bg-zinc-300" />
              <span className="h-2.5 w-2.5 rounded-full bg-zinc-300" />
              <span className="h-2.5 w-2.5 rounded-full bg-zinc-300" />
            </div>
            <span className="font-mono text-[11px] text-zinc-500">insightos / pipeline</span>
            <span className="text-[11px] font-medium text-emerald-700">Live Architecture</span>
          </div>

          <div className="grid divide-y divide-zinc-200 sm:grid-cols-4 sm:divide-x sm:divide-y-0">
            {WORKFLOW_STEPS.map((item) => (
              <div key={item.step} className="p-5">
                <span className="font-mono text-[11px] font-medium text-emerald-700">
                  {item.step}
                </span>
                <div className="mt-2 text-sm font-semibold text-zinc-900">{item.label}</div>
                <p className="mt-1 text-xs leading-relaxed text-zinc-500">{item.detail}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Capabilities */}
      <section id="features" className="mx-auto max-w-6xl px-4 py-16 sm:px-6 sm:py-20">
        <div className="max-w-2xl">
          <h2 className="text-2xl font-semibold tracking-tight text-zinc-950">
            Built for accuracy before hype
          </h2>
          <p className="mt-2 text-sm text-zinc-600">
            Classical statistics and deterministic SQL handle the math. The AI analyst handles
            language, routing, and cited explanations.
          </p>
        </div>

        <div className="mt-10 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {CAPABILITIES.map(({ icon: Icon, title, description }) => (
            <div
              key={title}
              className="rounded-xl border border-zinc-200/90 bg-white p-6 transition-colors hover:border-zinc-300"
            >
              <span className="inline-flex h-9 w-9 items-center justify-center rounded-lg bg-zinc-100 text-zinc-800">
                <Icon className="h-4 w-4" />
              </span>
              <h3 className="mt-4 text-sm font-semibold text-zinc-950">{title}</h3>
              <p className="mt-1.5 text-xs leading-relaxed text-zinc-600">{description}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Trust & Boundary */}
      <section id="trust" className="bg-white">
        <div className="mx-auto flex max-w-6xl flex-col gap-6 px-4 py-14 sm:flex-row sm:items-center sm:justify-between sm:px-6">
          <div className="max-w-xl space-y-2">
            <h2 className="text-lg font-semibold text-zinc-950">
              Strict decision-support boundaries
            </h2>
            <p className="text-sm text-zinc-600">
              InsightOS never claims causation from correlation, never infers profit without cost
              inputs, and never exposes another merchant&apos;s data.
            </p>
          </div>
          <div className="flex flex-col gap-2 text-xs text-zinc-700">
            <div className="inline-flex items-center gap-2">
              <Lock className="h-3.5 w-3.5 text-emerald-600" />
              PostgreSQL RLS enforced on all tenant tables
            </div>
            <div className="inline-flex items-center gap-2">
              <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
              Allowlisted read-only analyst tools
            </div>
            <div className="inline-flex items-center gap-2">
              <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" />
              Formula-escaped CSV exports & audited deletion
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
