"use client";

import { ForecastLine } from "@/components/charts";
import { ForecastArt } from "@/components/graphics/illustrations";
import { ConnectNotice } from "@/components/layout/connect-notice";
import { CountUp, Empty, Notice, PageHeader, Panel, SelectField, Tag, TextField } from "@/components/ui";
import { plural } from "@/lib/format";
import { GUEST_READ_ONLY, useIsGuest } from "@/lib/use-me";
import { Reliability } from "./reliability";
import { calibrationOf, savedHorizon, type ForecastRun, type Horizon, type ScopeType } from "./types";
import { useForecast } from "./use-forecast";

/** What the saved run is, so it is never mistaken for the horizon picked in the form. */
export function SavedRunLine({ run }: { run: ForecastRun }) {
  const saved = run.created_at ? new Date(run.created_at).toLocaleString() : null;
  return (
    <p className="text-[14px] text-smoke">
      Saved run: {savedHorizon(run)}-day horizon, history up to {run.cutoff_date}
      {saved ? `, saved ${saved}` : ""}, model {run.algorithm}.
    </p>
  );
}

export function ForecastPanel({ run }: { run: ForecastRun }) {
  const { points, metrics } = run;
  const total = Math.round(points.reduce((sum, p) => sum + p.point_units, 0));
  // Eligibility (enough history for a tested model) and calibration (a trustworthy 80% interval)
  // are separate questions with separate answers.
  const calibrated = calibrationOf(run) === "calibrated";
  return (
    <Panel
      title="Forecasted daily units"
      aside={
        <span className="flex flex-wrap gap-2">
          <Tag tone={metrics.eligible ? "good" : "warn"}>{metrics.eligible ? "Eligible model" : "Fallback / Sparse"}</Tag>
          {points.length > 0 && (
            <Tag tone={calibrated ? "good" : "neutral"}>
              {calibrated ? "80% interval calibrated" : "No calibrated interval"}
            </Tag>
          )}
        </span>
      }
    >
      <SavedRunLine run={run} />
      {points.length === 0 ? (
        <p className="text-smoke">There is no sales history for this scope yet, so there is nothing to forecast.</p>
      ) : (
        <>
          <p className="mt-4 mb-9 flex flex-wrap items-end gap-x-4 gap-y-2">
            <span className="figure text-[clamp(56px,8vw,112px)] tracking-[-0.055em]">
              <CountUp value={total} format={(n) => n.toLocaleString()} />
            </span>
            <span className="pb-2 text-[18px] leading-snug">
              units expected
              <br />
              over {plural(points.length, "day")}
            </span>
          </p>
          <div className="grid gap-x-10 gap-y-8 xl:grid-cols-[1fr_330px]">
            <ForecastLine
              key={run.run_id}
              data={points.map((p) => ({
                date: p.forecast_date,
                value: p.point_units,
                lower: calibrated ? p.lower_units : null,
                upper: calibrated ? p.upper_units : null,
              }))}
            />
            <div className="max-h-[360px] overflow-y-auto pr-3" tabIndex={0} role="region" aria-label="Forecast values">
              <table className="ledger text-[14px]">
                <thead className="sticky top-0 bg-white">
                  <tr>
                    <th>Date</th>
                    <th className="text-right">Units</th>
                    <th className="text-right">80% interval</th>
                  </tr>
                </thead>
                <tbody>
                  {points.map((p) => (
                    <tr key={p.forecast_date}>
                      <td className="whitespace-nowrap">{p.forecast_date}</td>
                      <td className="text-right font-semibold">{p.point_units}</td>
                      <td className="text-right whitespace-nowrap text-smoke">
                        {calibrated ? `${p.lower_units} – ${p.upper_units}` : "Not calibrated"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </Panel>
  );
}

export function Forecasts() {
  const f = useForecast();
  const guest = useIsGuest();
  const otherHorizon = f.run && !guest && f.run.points.length > 0 && savedHorizon(f.run) !== f.horizon;
  return (
    <>
      <PageHeader copy="canary" title="Forecasts" art={<ForecastArt />}>
        Daily unit demand for the next 7, 14 or 30 days, tested against past sales. You get an 80%
        interval when there is enough history.
      </PageHeader>

      <section aria-label="Forecast options" className="flex flex-col gap-4 md:flex-row md:items-end">
        {!guest && (
          <SelectField
            id="horizon"
            label="Horizon for a new forecast"
            className="md:w-52"
            value={f.horizon}
            onChange={(e) => f.setHorizon(Number(e.target.value) as Horizon)}
            options={[7, 14, 30].map((n) => ({ value: String(n), label: `${n} Days` }))}
          />
        )}
        <SelectField
          id="scope"
          label="Scope"
          className="md:w-48"
          value={f.scopeType}
          onChange={(e) => f.setScopeType(e.target.value as ScopeType)}
          options={[
            { value: "store", label: "Store Total" },
            { value: "category", label: "Category" },
            { value: "sku", label: "SKU" },
          ]}
        />
        {f.scopeType !== "store" && (
          <TextField
            id="scope-key"
            label={f.scopeType === "category" ? "Category Name" : "SKU Code"}
            className="anim-rise md:w-60"
            value={f.name}
            onChange={(e) => f.setName(e.target.value)}
            placeholder={f.scopeType === "category" ? "e.g. Drinkware" : "e.g. SKU-A"}
          />
        )}
        {!guest && (
          <button type="button" disabled={f.busy || !f.ready} onClick={f.generate} className="btn btn-dark">
            {f.busy ? "Forecasting..." : "Generate Forecast"}
          </button>
        )}
      </section>

      {guest && (
        <Notice tone="info">
          {GUEST_READ_ONLY} New forecasts can&rsquo;t be trained in the demo; you&rsquo;re seeing the forecasts
          precomputed when it was built (the store total has one). The panel says which horizon and history the
          saved run used.
        </Notice>
      )}
      {otherHorizon && f.run && (
        <p className="text-[14px] text-smoke">
          You picked {f.horizon} days: that applies to the next forecast you generate. Below is the saved{" "}
          {savedHorizon(f.run)}-day run.
        </p>
      )}
      {f.error && <Notice tone="error">{f.error}</Notice>}
      <ConnectNotice>
        Forecasts are built from your order history. Set up a store and import some orders first.
      </ConnectNotice>
      {f.connected && !f.error && !f.loading && !f.run && (
        guest ? (
          <Empty title="No saved forecast for this scope" art={<ForecastArt />}>
            The demo has precomputed forecasts for the store total only. Switch the scope to Store Total, or create a
            free account to generate forecasts for your own categories and SKUs.
          </Empty>
        ) : (
          <Empty title="No forecast for this scope yet" art={<ForecastArt />}>
            Choose a horizon and generate one.
          </Empty>
        )
      )}
      {f.run && (
        <>
          <ForecastPanel run={f.run} />
          <Reliability run={f.run} />
        </>
      )}
    </>
  );
}
