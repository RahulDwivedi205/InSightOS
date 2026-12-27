import Link from "next/link";
import { HeatField } from "@/components/graphics/heat-field";
import { TillRoll } from "@/components/graphics/till-roll";
import { SiteHeader } from "@/components/layout/site-header";
import { SweepLink } from "@/components/ui";
import { DEMO_LINES } from "@/lib/demo-store";

export function Hero({ apiStatus }: { apiStatus: string | null }) {
  return (
    <div className="relative overflow-hidden">
      <HeatField values={DEMO_LINES.map((l) => (l.canceled ? 0 : l.minor))} />
      <SiteHeader />
      <section className="relative mx-auto max-w-[1440px] px-5 pb-10 sm:px-8 lg:min-h-[calc(100svh-80px)]">
        <TillRoll className="h-[400px] sm:h-[520px] lg:absolute lg:inset-y-0 lg:right-0 lg:h-full lg:w-[66%]" />
        <div className="relative lg:pointer-events-none lg:flex lg:min-h-[calc(100svh-120px)] lg:flex-col lg:justify-between lg:pt-8">
          <h1 className="headline text-[clamp(58px,11.2vw,184px)] tracking-[-0.055em]">
            Orders in
            <br />
            answers
            <br />
            out
          </h1>
          <div className="mt-8 max-w-[430px] lg:pointer-events-auto lg:mt-0">
            <p className="text-[18px] leading-snug font-medium">
              Upload your store&rsquo;s sales CSVs. InsightOS checks every row, then gives you a
              dashboard, demand forecasts, alerts on unusual days, and answers that show their
              working.
            </p>
            <div className="mt-7 flex flex-wrap items-center gap-x-7 gap-y-4">
              <SweepLink href="/onboarding" tone="dark">
                Get started
              </SweepLink>
              <Link href="/dashboard" className="text-[16px] font-semibold underline decoration-2 underline-offset-[6px] hover:decoration-4">
                Open the dashboard
              </Link>
            </div>
            <p className="mt-6 text-[14px] font-medium">
              {apiStatus ? `API connected (${apiStatus})` : "API offline (start FastAPI on :8000)"}
            </p>
          </div>
        </div>
      </section>
    </div>
  );
}
