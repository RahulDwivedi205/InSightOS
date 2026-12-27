import { SelectField, TextField } from "@/components/ui";
import { addDays, today } from "@/lib/format";
import type { Filters } from "./types";
import { DEMO_RANGE } from "./use-dashboard";

const lastDays = (n: number) => () => {
  const end = addDays(today(), 1);
  return { start: addDays(end, -n), end };
};

const PRESETS: Array<{ label: string; range: () => { start: string; end: string } }> = [
  { label: "Demo days", range: () => DEMO_RANGE },
  { label: "7 days", range: lastDays(7) },
  { label: "30 days", range: lastDays(30) },
  { label: "90 days", range: lastDays(90) },
];

export function FilterBar({
  filters,
  categories,
  loading,
  disabled,
  onChange,
  onApply,
}: {
  filters: Filters;
  categories: string[];
  loading: boolean;
  disabled: boolean;
  onChange: (next: Partial<Filters>) => void;
  onApply: () => void;
}) {
  return (
    <section aria-label="Filters" className="flex flex-wrap items-end gap-x-4 gap-y-4">
      <div className="flex w-full gap-1 sm:w-auto" role="group" aria-label="Quick ranges">
        {PRESETS.map(({ label, range }) => {
          const { start, end } = range();
          const on = filters.start === start && filters.end === end;
          return (
            <button
              key={label}
              type="button"
              aria-pressed={on}
              onClick={() => onChange({ start, end })}
              className={`btn flex-1 px-3 whitespace-nowrap ${on ? "bg-ink text-white" : "bg-white hover:bg-ink hover:text-white"}`}
            >
              {label}
            </button>
          );
        })}
      </div>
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
