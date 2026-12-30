import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { AlertCard } from "@/features/alerts/alert-card";
import type { AlertItem } from "@/features/alerts/types";

const alert = (over: Partial<AlertItem> = {}): AlertItem => ({
  id: "a1",
  event_date: "2026-12-26", // a Saturday
  scope_type: "store",
  scope_key: "store",
  metric: "units",
  observed: 12,
  expected: 40,
  score: 3.4,
  severity: "high",
  status: "open",
  evidence: {
    direction: "drop",
    deviation_pct: -70,
    top_contributors: [{ sku: "CHAI-01", units: 5, net_sales_minor: 1000 }],
    note: "Fewer than usual for a Saturday.",
  },
  ...over,
});

const renderCard = (item: AlertItem, onStatus = vi.fn(), busy = false) => {
  render(
    <ul>
      <AlertCard alert={item} located={false} busy={busy} onStatus={onStatus} />
    </ul>
  );
  return onStatus;
};

describe("AlertCard", () => {
  it("shows the day, metric and evidence", () => {
    renderCard(alert());
    const card = screen.getByRole("listitem");
    expect(within(card).getByText("Saturday")).toBeInTheDocument();
    expect(within(card).getByRole("heading", { level: 3, name: "26 Dec" })).toBeInTheDocument();
    expect(card).toHaveTextContent("Units sold");
    expect(card).toHaveTextContent("(drop)");
    expect(card).toHaveTextContent("-70%");
    expect(card).toHaveTextContent("3.4σ");
    expect(card).toHaveTextContent("Biggest sellers that day: CHAI-01 (5 units)");
    expect(card).toHaveTextContent("Fewer than usual for a Saturday.");
  });

  it("sends the chosen status for an open alert", async () => {
    const onStatus = renderCard(alert());
    await userEvent.click(screen.getByRole("button", { name: "Acknowledge" }));
    await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(onStatus.mock.calls).toEqual([["acknowledged"], ["dismissed"]]);
  });

  it("disables the actions while busy", () => {
    renderCard(alert(), vi.fn(), true);
    expect(screen.getByRole("button", { name: "Acknowledge" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Dismiss" })).toBeDisabled();
  });

  it("offers no actions once handled, and marks historical alerts and non-store scopes", () => {
    renderCard(
      alert({
        status: "acknowledged",
        is_backfill: true,
        scope_type: "category",
        scope_key: "Tea",
        evidence: { deviation_pct: null },
      })
    );
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    const card = screen.getByRole("listitem");
    expect(card).toHaveTextContent("Historical");
    expect(card).toHaveTextContent("· category Tea");
    expect(card).toHaveTextContent("(deviation)");
    expect(card).toHaveTextContent("Deviation—");
  });
});
