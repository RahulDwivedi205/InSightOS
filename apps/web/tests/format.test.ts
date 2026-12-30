import { describe, expect, it } from "vitest";
import {
  addDays,
  formatAmount,
  formatMetric,
  formatMoney,
  formatPercent,
  plural,
  shortDate,
  weekdayIndex,
} from "@/lib/format";
import { withCurrent } from "@/lib/options";

// Grouping and decimal marks follow the machine's locale, so expected amounts are built the same way.
const local = (n: number) => n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });

describe("money and numbers", () => {
  it("converts minor units (paise, cents) to two decimal places", () => {
    expect(formatAmount(123456)).toBe(local(1234.56));
    expect(formatAmount(5)).toBe(local(0.05));
  });

  it("prefixes the currency and shows a dash for a missing amount", () => {
    expect(formatMoney(250000, "INR")).toBe(`INR ${local(2500)}`);
    expect(formatMoney(null, "INR")).toBe("—");
  });

  it("formats *_minor metrics as money and others as plain counts", () => {
    expect(formatMetric("net_sales_minor", 1999)).toBe(local(19.99));
    expect(formatMetric("units", 42)).toBe("42");
  });

  it("formats fractions as one-decimal percentages", () => {
    expect(formatPercent(0.1234)).toBe("12.3%");
    expect(formatPercent(null)).toBe("—");
    expect(formatPercent(undefined)).toBe("—");
  });

  it("pluralises", () => {
    expect(plural(1, "order")).toBe("1 order");
    expect(plural(3, "order")).toBe("3 orders");
    expect(plural(2, "category", "categories")).toBe("2 categories");
  });
});

describe("calendar days", () => {
  it("reads YYYY-MM-DD as a UTC day so it never shifts", () => {
    expect(shortDate("2026-03-05")).toBe("05 Mar");
  });

  it("counts weekdays from Monday = 0", () => {
    expect(weekdayIndex("2026-12-28")).toBe(0); // Monday
    expect(weekdayIndex("2027-01-03")).toBe(6); // Sunday
  });

  it("adds days across month and year ends", () => {
    expect(addDays("2026-12-30", 3)).toBe("2027-01-02");
    expect(addDays("2026-03-01", -1)).toBe("2026-02-28");
  });
});

describe("withCurrent", () => {
  it("keeps a saved value selectable when it isn't one of the usual choices", () => {
    expect(withCurrent(["UTC", "Asia/Kolkata"], "Africa/Lagos")).toEqual(["Africa/Lagos", "UTC", "Asia/Kolkata"]);
  });

  it("leaves the list alone for a usual or empty value", () => {
    const options = ["UTC", "Asia/Kolkata"];
    expect(withCurrent(options, "UTC")).toBe(options);
    expect(withCurrent(options, "")).toBe(options);
  });
});
