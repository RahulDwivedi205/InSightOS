import { ArrowDown, ArrowUp } from "lucide-react";
import { Tag } from "@/components/ui";
import { formatMetric, shortDate, WEEKDAY_NAMES, weekdayIndex } from "@/lib/format";
import { metricLabel, type AlertItem, type AlertStatus } from "./types";

/** The day's bar against a marker for what the same weekday usually brings. */
function Gauge({ alert }: { alert: AlertItem }) {
  const max = Math.max(alert.observed, alert.expected, 1) * 1.04;
  const at = (n: number) => `${(Math.max(0, n) / max) * 100}%`;
  return (
    <div>
      <div className="relative h-9 bg-ink/7" aria-hidden="true">
        <div
          className={`h-full rounded-r-[4px] ${alert.status === "open" ? "bg-signal" : "bg-ink/40"}`}
          style={{ width: at(alert.observed) }}
        />
        <div className="absolute -inset-y-1.5 w-[3px] bg-ink" style={{ left: at(alert.expected) }} />
      </div>
      <dl className="mt-3 flex flex-wrap gap-x-9 gap-y-2 text-[14px]">
        {[
          ["Observed", formatMetric(alert.metric, alert.observed)],
          [alert.evidence.baseline ? "Expected" : "Expected (median)", formatMetric(alert.metric, alert.expected)],
          ["Deviation", alert.evidence.deviation_pct != null ? `${alert.evidence.deviation_pct}%` : "—"],
          ["Robust score", `${alert.score}σ`],
        ].map(([label, value]) => (
          <div key={label}>
            <dt className="text-[13px] text-smoke">{label}</dt>
            <dd className="font-semibold tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

export function AlertCard({
  alert,
  located,
  busy,
  onStatus,
}: {
  alert: AlertItem;
  located: boolean;
  busy: boolean;
  /** Left out for a read-only visitor: no acknowledge or dismiss buttons. */
  onStatus?: (status: AlertStatus) => void;
}) {
  const up = alert.evidence.direction === "spike" || alert.observed > alert.expected;
  const Arrow = up ? ArrowUp : ArrowDown;
  const open = alert.status === "open";
  const contributors = alert.evidence.top_contributors ?? [];
  return (
    <li
      id={`alert-${alert.id}`}
      tabIndex={-1}
      className={`grid gap-x-9 gap-y-5 rounded-panel p-5 sm:p-7 lg:grid-cols-[180px_1fr_auto] ${
        open ? "bg-white" : "bg-white/50"
      } ${located ? "located" : ""}`}
    >
      <div>
        <p className="text-[14px] text-smoke">{WEEKDAY_NAMES[weekdayIndex(alert.event_date)]}</p>
        <h3 className="figure mt-1 text-[34px]">{shortDate(alert.event_date)}</h3>
        <p className="mt-1.5 text-[13px] text-smoke">{alert.event_date}</p>
        <div className="mt-3 flex items-center gap-2">
          <Tag tone={alert.severity === "high" ? "solid" : alert.severity === "medium" ? "warn" : "neutral"}>
            {alert.severity}
          </Tag>
          <span className="text-[14px] text-smoke">{alert.status}</span>
        </div>
        {alert.is_backfill && (
          <p className="mt-2">
            <Tag tone="neutral">Historical</Tag>
          </p>
        )}
      </div>
      <div className="min-w-0">
        <p className="mb-4 flex items-center gap-2 text-[18px] font-semibold">
          <Arrow className="h-5 w-5" aria-hidden="true" />
          {metricLabel(alert.metric)}
          {alert.scope_type !== "store" && (
            <span className="font-normal">
              · {alert.scope_type} {alert.scope_key}
            </span>
          )}
          <span className="font-normal text-smoke">({alert.evidence.direction ?? "deviation"})</span>
        </p>
        <Gauge alert={alert} />
        {contributors.length > 0 && (
          <p className="mt-4 text-[14px]">
            Biggest sellers that day:{" "}
            {contributors.map((c) => `${c.sku} (${c.units.toLocaleString()} units)`).join(", ")}
          </p>
        )}
        {Object.entries(alert.evidence.contributors ?? {}).map(([dim, rows]) =>
          rows.length > 0 && dim !== "product" ? (
            <p key={dim} className="mt-3 text-[14px]">
              Most of the change by {dim}:{" "}
              {rows.map((r) => `${r.segment} (${Math.round(r.share_of_change * 100)}%)`).join(", ")}
            </p>
          ) : null
        )}
        {alert.evidence.flagged_through && (
          <p className="mt-2 text-[14px]">Raised through {alert.evidence.flagged_through}.</p>
        )}
        {alert.evidence.investigation_steps && alert.evidence.investigation_steps.length > 0 && (
          <details className="mt-3 text-[14px]">
            <summary className="cursor-pointer font-semibold">What to check</summary>
            <ol className="mt-2 list-decimal space-y-1 pl-5">
              {alert.evidence.investigation_steps.map((step) => <li key={step}>{step}</li>)}
            </ol>
          </details>
        )}
        {alert.evidence.baseline && <p className="mt-2 text-[14px] text-smoke">Expected: {alert.evidence.baseline}.</p>}
        {alert.evidence.note && <p className="mt-2 text-[14px] text-smoke">{alert.evidence.note}</p>}
      </div>
      {open && onStatus && (
        <div className="flex gap-2 lg:flex-col">
          <button type="button" disabled={busy} onClick={() => onStatus("acknowledged")} className="btn btn-sm btn-dark">
            Acknowledge
          </button>
          <button type="button" disabled={busy} onClick={() => onStatus("dismissed")} className="btn btn-sm btn-line">
            Dismiss
          </button>
        </div>
      )}
    </li>
  );
}
