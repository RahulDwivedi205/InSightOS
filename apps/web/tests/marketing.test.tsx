import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { AnalystSample } from "@/features/marketing/analyst-sample";
import { benchTotals, BenchProvider, START_CANCELED, START_REFUNDED } from "@/features/marketing/bench";
import { OrderBench } from "@/features/marketing/order-bench";
import { deviationPct, SampleAlerts } from "@/features/marketing/sample-alerts";
import { SAMPLE_ALERTS } from "@/features/marketing/sample-data";

describe("demo store totals", () => {
  it("match the mini store's expected metrics as loaded", () => {
    // apps/api/app/demo_data/mini_store/expected_metrics.json: net 2,990.00, 3 orders, 6 units
    expect(benchTotals(START_CANCELED, START_REFUNDED)).toEqual({
      gross: 330000, discounts: 11000, refunds: 20000, net: 299000, orders: 3, units: 6,
    });
  });

  it("add the refund back when it is taken back", () => {
    expect(benchTotals(START_CANCELED, new Set()).net).toBe(319000);
  });
});

function Homepage() {
  return (
    <BenchProvider>
      <OrderBench />
      <AnalystSample />
    </BenchProvider>
  );
}

describe("AI analyst sample answer", () => {
  it("follows the order bench (regression: it stayed at INR 2,990.00)", async () => {
    render(<Homepage />);
    expect(screen.getByText(/Net item sales were INR 2,990\.00, across 3 eligible orders and 6 units/)).toBeInTheDocument();
    expect(screen.getByText(/demo store as loaded/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /Refunded/ }));
    expect(screen.getByText(/Net item sales were INR 3,190\.00, across 3 eligible orders and 6 units/)).toBeInTheDocument();
    expect(screen.getByText(/with your changes above/)).toBeInTheDocument();

    const cancelButtons = screen.getAllByRole("button", { name: "Cancel" });
    await userEvent.click(cancelButtons[0]); // order 1001: gross 2,300 - discounts 60, refund already taken back
    expect(screen.getByText(/INR 2,240\.00, across 2 eligible orders and 4 units/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Reset the demo store" }));
    expect(screen.getByText(/INR 2,990\.00, across 3 eligible orders and 6 units/)).toBeInTheDocument();
  });
});

describe("sample alerts", () => {
  it("open details on click and close on Escape (regression: the marks did nothing)", async () => {
    render(<SampleAlerts />);
    const mark = screen.getByRole("button", { name: /2026-11-27/ });
    await userEvent.click(mark);
    const details = screen.getByRole("region", { name: "Sample alert on 2026-11-27" });
    const blackFriday = SAMPLE_ALERTS.find((a) => a.date === "2026-11-27")!;
    expect(within(details).getByText(`+${deviationPct(blackFriday)}%`)).toBeInTheDocument();
    expect(within(details).getByText("high")).toBeInTheDocument();
    expect(within(details).getByText("open")).toBeInTheDocument();
    expect(within(details).getByText(/Business impact:/)).toBeInTheDocument();
    expect(within(details).getByText(/\+INR 89,400\.00 net sales/)).toBeInTheDocument();
    expect(mark).toHaveAttribute("aria-pressed", "true");

    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("region", { name: /Sample alert/ })).not.toBeInTheDocument();
  });

  it("move between alerts with the arrow keys in date order", async () => {
    render(<SampleAlerts />);
    const first = screen.getByRole("button", { name: /2026-10-09/ });
    first.focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByRole("button", { name: /2026-10-24/ })).toHaveFocus();
    expect(screen.getByRole("region", { name: "Sample alert on 2026-10-24" })).toBeInTheDocument();
    await userEvent.keyboard("{End}");
    expect(screen.getByRole("region", { name: "Sample alert on 2026-12-06" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Close alert details" }));
    expect(screen.queryByRole("region", { name: /Sample alert/ })).not.toBeInTheDocument();
  });

  it("compute deviation from the figures, not a typed-in number", () => {
    expect(deviationPct({ observed: 150, expected: 100 })).toBe(50);
    expect(deviationPct({ observed: 3110000, expected: 4820000 })).toBe(-35.5);
  });
});
