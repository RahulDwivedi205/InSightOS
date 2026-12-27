import Link from "next/link";
import { ArrowUpRight } from "lucide-react";
import type { CSSProperties, ReactNode } from "react";
import { ForecastLine, Seismograph } from "@/components/charts";
import { PipelineArt, PrinterArt } from "@/components/graphics/illustrations";
import { SAMPLE_FORECAST, SAMPLE_TREMORS } from "./sample-data";

function Part({
  i,
  colour,
  name,
  href,
  title,
  text,
  children,
  wideArt = false,
}: {
  i: number;
  colour: string;
  name: string;
  href: string;
  title: ReactNode;
  text: string;
  children: ReactNode;
  wideArt?: boolean;
}) {
  return (
    <section className={`part ${colour}`} style={{ "--i": i } as CSSProperties}>
      <Link href={href} className="group block border-b-2 border-current">
        <span className="mx-auto flex h-[60px] max-w-[1440px] items-center justify-between px-5 text-[18px] font-bold sm:px-8">
          {name}
          <span className="flex items-center gap-2 text-[15px] font-semibold group-hover:underline">
            Open
            <ArrowUpRight className="h-5 w-5 transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5" aria-hidden="true" />
          </span>
        </span>
      </Link>
      <div
        className={`mx-auto grid max-w-[1440px] items-center gap-x-16 gap-y-12 px-5 py-14 sm:px-8 lg:py-16 ${
          wideArt ? "lg:grid-cols-[1fr_1.5fr]" : "lg:grid-cols-[1.3fr_1fr]"
        }`}
      >
        <div className={wideArt ? "" : "lg:order-2"}>
          <h2 className="headline text-[clamp(42px,5.4vw,84px)]">{title}</h2>
          <p className="mt-6 max-w-[42ch] text-[18px] leading-relaxed">{text}</p>
        </div>
        <div className="min-w-0">{children}</div>
      </div>
    </section>
  );
}

const Sample = () => <p className="mb-6 text-[14px] font-semibold">Sample data</p>;

/** One form in four parts: what goes in, what comes next, what stands out, what you ask. */
export function FormParts() {
  return (
    <div>
      <Part
        i={0}
        colour="bg-mint"
        name="Data & Imports"
        href="/data"
        title="Bad rows stop here"
        text="Upload orders, items, products and refunds. Each problem is listed by file, row and field, and nothing reaches your figures until you confirm."
      >
        <PipelineArt stage="errors" />
        <p className="mx-auto mt-6 max-w-[560px] bg-white px-5 py-4 font-mono text-[14px] leading-relaxed">
          order_items.csv, row 14, quantity
          <br />
          <strong className="text-crimson">Quantity must be a positive integer: &apos;-2&apos;.</strong>
        </p>
      </Part>
      <Part
        i={1}
        wideArt
        colour="bg-canary"
        name="Forecasts"
        href="/forecasts"
        title="What comes next, with doubts"
        text="Unit demand for the store, a category or one SKU. You see the likely range, and whether the forecast beats simply repeating last week."
      >
        <div className="rounded-panel bg-white p-5 sm:p-8">
          <Sample />
          <ForecastLine data={SAMPLE_FORECAST} />
        </div>
      </Part>
      <Part
        i={2}
        colour="bg-pink"
        name="Alerts"
        href="/alerts"
        title="Quiet until it isn’t"
        text="Each day is compared with the same weekday in recent weeks. A spike or a drop only shows up when it is far outside your normal."
      >
        <div>
          <Sample />
          <Seismograph tremors={SAMPLE_TREMORS} />
        </div>
      </Part>
      <Part
        i={3}
        wideArt
        colour="bg-ink text-white"
        name="AI Analyst"
        href="/analyst"
        title="Ask it, then check it"
        text="Plain questions, answered by read-only queries. The query comes with the answer, and when something can’t be known, like profit without costs, it says so."
      >
        <div className="grid items-center gap-8 sm:grid-cols-[1.2fr_1fr]">
          <div className="receipt bg-white px-7 pt-7 text-ink">
            <p className="font-mono text-[14px]">What were net sales?</p>
            <p className="mt-4 text-[20px] leading-snug font-semibold">
              Net item sales were INR 2,990.00, across 3 eligible orders and 6 units.
            </p>
            <p className="mt-6 border-t border-dashed border-ink/40 pt-4 font-mono text-[13px]">
              Evidence: get_kpis, demo store
            </p>
          </div>
          <PrinterArt />
        </div>
      </Part>
    </div>
  );
}
