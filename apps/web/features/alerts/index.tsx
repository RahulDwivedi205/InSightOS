"use client";

import { useState } from "react";
import { Seismograph } from "@/components/charts";
import { AlertArt } from "@/components/graphics/illustrations";
import { ConnectNotice } from "@/components/layout/connect-notice";
import { Empty, Notice, PageHeader, SelectField } from "@/components/ui";
import { prefersReducedMotion } from "@/lib/motion";
import { GUEST_READ_ONLY, useIsGuest } from "@/lib/use-me";
import { AlertCard } from "./alert-card";
import { metricLabel, type AlertStatus } from "./types";
import { useAlerts } from "./use-alerts";

export function Alerts() {
  const a = useAlerts();
  const guest = useIsGuest();
  const [located, setLocated] = useState<string | null>(null);

  function locate(id: string) {
    setLocated(id);
    const card = document.getElementById(`alert-${id}`);
    card?.scrollIntoView({ block: "center", behavior: prefersReducedMotion() ? "auto" : "smooth" });
    card?.focus({ preventScroll: true });
  }

  return (
    <>
      <PageHeader
        copy="pink"
        title="Alerts"
        art={<AlertArt />}
        actions={
          <>
            {!guest && (
              <button
                type="button"
                disabled={a.scanning || !a.connected}
                onClick={a.detect}
                className="btn btn-dark"
              >
                {a.scanning ? "Scanning..." : "Run Anomaly Detection"}
              </button>
            )}
            <SelectField
              id="status-filter"
              label="Filter by status"
              hideLabel
              className="w-44"
              value={a.filter}
              onChange={(e) => a.setFilter(e.target.value as "all" | AlertStatus)}
              options={[
                { value: "all", label: "All Statuses" },
                { value: "open", label: "Open" },
                { value: "acknowledged", label: "Acknowledged" },
                { value: "dismissed", label: "Dismissed" },
              ]}
            />
          </>
        }
      >
        Days when sales or units moved far from normal, judged against the same weekday in recent weeks.
      </PageHeader>

      {guest && <Notice tone="info">{GUEST_READ_ONLY} Alerts were detected when the demo was built; acknowledging and dismissing are turned off.</Notice>}
      {a.error && <Notice tone="error">{a.error}</Notice>}
      {a.message && !a.error && <Notice tone="success">{a.message}</Notice>}
      <ConnectNotice>
        Alerts compare each day with your own history. Set up a store and import some orders first.
      </ConnectNotice>

      {a.connected && a.loaded && a.alerts.length === 0 && (
        <Empty title="All quiet" art={<AlertArt />}>
          No anomaly alerts found for this filter.
        </Empty>
      )}

      {a.alerts.length > 0 && (
        <>
          <section aria-label="Alerts over time" className="rounded-panel bg-white p-5 sm:p-7">
            <Seismograph
              onSelect={locate}
              tremors={a.alerts.map((x) => ({
                id: x.id,
                date: x.event_date,
                score: x.score,
                up: x.observed > x.expected,
                open: x.status === "open",
                label: `${x.event_date}, ${metricLabel(x.metric)}, ${x.score}σ from normal`,
              }))}
            />
          </section>
          <ul className="space-y-3">
            {a.alerts.map((alert) => (
              <AlertCard
                key={alert.id}
                alert={alert}
                located={located === alert.id}
                busy={a.updating}
                onStatus={guest ? undefined : (status) => a.setStatus(alert.id, status)}
              />
            ))}
          </ul>
        </>
      )}
    </>
  );
}
