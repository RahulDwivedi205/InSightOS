import { FigureStrip, Notice, Panel } from "@/components/ui";
import { formatPercent } from "@/lib/format";
import type { ForecastRun } from "./types";

function ErrorBar({ label, value, max, strong }: { label: string; value: number; max: number; strong?: boolean }) {
  return (
    <div>
      <div className="flex items-baseline justify-between gap-4">
        <dt className="text-[14px]">{label}</dt>
        <dd className="figure text-[26px]">{formatPercent(value)}</dd>
      </div>
      <div className="mt-1.5 h-4 bg-ink/7" aria-hidden="true">
        <div
          className={`h-full rounded-r-[4px] ${strong ? "bg-signal" : "bg-ink"}`}
          style={{ width: `${(value / max) * 100}%` }}
        />
      </div>
    </div>
  );
}

/** Puts the model's error next to that of the best simple rule on the same held-out days. */
export function Reliability({ run }: { run: ForecastRun }) {
  const { metrics } = run;
  const { wape, baseline_wape: baseline } = metrics;
  const rule = metrics.strongest_baseline_label ?? "repeating last week";
  const ruleTitle = rule.charAt(0).toUpperCase() + rule.slice(1);
  const better = wape != null && baseline != null && wape < baseline;
  return (
    <Panel
      title="How reliable is it?"
      aside={<span className="font-mono text-[14px] text-smoke">{run.algorithm}</span>}
    >
      <div className="grid gap-x-12 gap-y-8 lg:grid-cols-2">
        <div>
          {wape != null && baseline != null && (
            <>
              <p className="mb-5 text-[17px] leading-snug">
                {better
                  ? `On held-out past days, it missed by less than the best simple rule (${rule}).`
                  : `On held-out past days, no model beat the best simple rule (${rule}) by enough, so that is what it uses.`}
              </p>
              <dl className="space-y-4">
                <ErrorBar label="This forecast (WAPE)" value={wape} max={Math.max(wape, baseline, 0.01)} strong />
                <ErrorBar label={`${ruleTitle} (baseline WAPE)`} value={baseline} max={Math.max(wape, baseline, 0.01)} />
              </dl>
            </>
          )}
          <p className="mt-5 text-[15px] leading-relaxed text-smoke first:mt-0">
            Trained on {metrics.observations ?? 0} days ({metrics.nonzero_days ?? 0} with sales) up to{" "}
            {run.cutoff_date}, data version v{run.data_version}.
          </p>
        </div>
        <div className="space-y-6">
          {metrics.eligible && (
            <FigureStrip
              items={[
                { label: "MAE (units/day)", value: metrics.mae?.toFixed(1) ?? "—" },
                { label: "Signed bias", value: formatPercent(metrics.signed_bias) },
              ]}
            />
          )}
          {metrics.limitations && metrics.limitations.length > 0 && (
            <Notice tone="warning">
              <div className="font-semibold">Limitations & assumptions</div>
              <ul className="mt-1.5 space-y-1">
                {metrics.limitations.map((text) => (
                  <li key={text}>{text}</li>
                ))}
              </ul>
            </Notice>
          )}
        </div>
      </div>
    </Panel>
  );
}
