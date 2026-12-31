"use client";

import { useEffect, useRef, useState } from "react";
import { ArrowDown, ArrowUp, X } from "lucide-react";
import { Seismograph } from "@/components/charts";
import { Tag } from "@/components/ui";
import { formatAmount, WEEKDAY_NAMES, weekdayIndex } from "@/lib/format";
import { SAMPLE_ALERTS, SAMPLE_TREMORS, type SampleAlert } from "./sample-data";

/** Deviation from the expected value, as a signed percentage with one decimal. */
export function deviationPct(a: Pick<SampleAlert, "observed" | "expected">): number {
  return Math.round(((a.observed - a.expected) / a.expected) * 1000) / 10;
}

/** The gap between the day and its normal, in the metric's own unit. */
export function impactText(a: SampleAlert): string {
  const gap = a.observed - a.expected;
  const sign = gap >= 0 ? "+" : "−";
  return a.metric === "units"
    ? `${sign}${Math.abs(gap).toLocaleString()} units against a normal day`
    : `${sign}INR ${formatAmount(Math.abs(gap))} net sales against a normal day`;
}

const value = (a: SampleAlert, n: number) => (a.metric === "units" ? `${n.toLocaleString()} units` : `INR ${formatAmount(n)}`);

function Details({ alert, onClose }: { alert: SampleAlert; onClose: () => void }) {
  const up = alert.observed > alert.expected;
  const Arrow = up ? ArrowUp : ArrowDown;
  const dev = deviationPct(alert);
  return (
    <div className="anim-rise mt-6 rounded-panel bg-white p-5 sm:p-6" role="region" aria-label={`Sample alert on ${alert.date}`} aria-live="polite">
      <div className="flex items-start justify-between gap-4">
        <div>
          <p className="text-[13px] text-smoke">{WEEKDAY_NAMES[weekdayIndex(alert.date)]}, {alert.date}</p>
          <p className="mt-1 flex items-center gap-2 text-[19px] font-semibold">
            <Arrow className="h-5 w-5" aria-hidden="true" />
            {alert.metric === "units" ? "Units sold" : "Net sales"} {up ? "spike" : "drop"}
          </p>
        </div>
        <button type="button" onClick={onClose} aria-label="Close alert details" className="-mt-1 -mr-2 grid h-10 w-10 place-items-center rounded-control hover:bg-ink/7">
          <X className="h-5 w-5" aria-hidden="true" />
        </button>
      </div>
      <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-3 text-[14px] sm:grid-cols-3">
        {[
          ["Severity", <Tag key="s" tone={alert.severity === "high" ? "solid" : alert.severity === "medium" ? "warn" : "neutral"}>{alert.severity}</Tag>],
          ["Status", alert.status],
          ["Deviation", `${dev > 0 ? "+" : ""}${dev}%`],
          ["Observed", value(alert, alert.observed)],
          ["Expected", value(alert, alert.expected)],
          ["Distance from normal", `${alert.score}σ`],
        ].map(([label, v]) => (
          <div key={String(label)}>
            <dt className="text-[12px] text-smoke">{label}</dt>
            <dd className="font-semibold tabular-nums">{v}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-4 border-t border-dashed border-ink/30 pt-3 text-[14px]">
        <strong className="font-semibold">Business impact:</strong> {impactText(alert)}.
      </p>
      <p className="mt-1.5 text-[14px] text-smoke">{alert.context}</p>
    </div>
  );
}

/** The homepage's sample alerts: pick a mark (or use the arrow keys) to read its details;
    Escape or the close button puts them away. */
export function SampleAlerts() {
  const [selected, setSelected] = useState<string | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const alert = SAMPLE_ALERTS.find((a) => a.date === selected) ?? null;

  useEffect(() => {
    if (!selected) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setSelected(null);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [selected]);

  return (
    <div ref={box}>
      <p className="mb-6 text-[14px] font-semibold">Sample data. Pick an alert to see why it was raised.</p>
      <Seismograph tremors={SAMPLE_TREMORS} selected={selected} onSelect={(id) => setSelected((cur) => (cur === id ? null : id))} />
      {alert && (
        <Details
          alert={alert}
          onClose={() => {
            setSelected(null);
            box.current?.querySelector<HTMLButtonElement>("button[aria-pressed]")?.focus();
          }}
        />
      )}
    </div>
  );
}
