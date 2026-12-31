import { SelectField, TextField } from "@/components/ui";
import { PRESET_DAYS, presetRange } from "@/lib/data-range";
import type { Filters } from "./types";
import { DEMO_RANGE } from "./use-dashboard";

/** True when every order of the store falls on the bundled mini store's demo days. */
const isMiniStore = (first: string | null | undefined, last: string | null | undefined) =>
  Boolean(first && last && first >= DEMO_RANGE.start && last < DEMO_RANGE.end);

/**
 * 7, 30 and 90-day buttons ending on the store's latest order date (`last`), so a store whose data
 * stops before today still gets complete periods. Shared by the dashboard and analytics screens.
 */
export function QuickRanges({
  start,
  end,
  first,
  last,
  onChange,
  className = "",
}: {
  start: string;
  end: string;
  first?: string | null;
  last?: string | null;
  onChange: (range: { start: string; end: string }) => void;
  className?: string;
}) {
  const presets = [
    ...(isMiniStore(first, last) ? [{ label: "Demo days", range: DEMO_RANGE }] : []),
    ...PRESET_DAYS.map((n) => ({ label: `${n} days`, range: presetRange(n, last) })),
  ];
  return (
    <div className={`flex w-full gap-1 sm:w-auto ${className}`} role="group" aria-label="Quick ranges">
      {presets.map(({ label, range }) => {
        const on = start === range.start && end === range.end;
        return (
          <button
            key={label}
            type="button"
            aria-pressed={on}
            title={`${range.start} to ${range.end} (end exclusive)`}
            onClick={() => onChange(range)}
            className={`btn flex-1 px-3 whitespace-nowrap ${on ? "bg-ink text-white" : "bg-white hover:bg-ink hover:text-white"}`}
          >
            {label}
          </button>
        );
      })}
    </div>
  );
}

export function FilterBar({
  filters,
  categories,
  first,
  last,
  loading,
  disabled,
  onChange,
  onApply,
}: {
  filters: Filters;
  categories: string[];
  first?: string | null;
  last?: string | null;
  loading: boolean;
  disabled: boolean;
  onChange: (next: Partial<Filters>) => void;
  onApply: () => void;
}) {
  return (
    <section aria-label="Filters" className="flex flex-wrap items-end gap-x-4 gap-y-4">
      <QuickRanges start={filters.start} end={filters.end} first={first} last={last} onChange={onChange} />
      <TextField
        id="start"
        label="Start (inclusive)"
        type="date"
        value={filters.start}
        onChange={(e) => onChange({ start: e.target.value })}
        className="min-w-[140px] flex-1"
      />
      <TextField
        id="end"
        label="End (exclusive)"
        type="date"
        value={filters.end}
        onChange={(e) => onChange({ end: e.target.value })}
        className="min-w-[140px] flex-1"
      />
      <SelectField
        id="category"
        label="Category"
        value={filters.category}
        onChange={(e) => onChange({ category: e.target.value })}
        options={[{ value: "all", label: "All Categories" }, ...categories]}
        className="min-w-[160px] flex-1"
      />
      <button type="button" onClick={onApply} disabled={loading || disabled} className="btn btn-dark min-w-28 max-sm:flex-1">
        {loading ? "Loading..." : "Apply"}
      </button>
    </section>
  );
}
