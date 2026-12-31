import type { ReactNode } from "react";
import { formatMoney, formatPercent } from "@/lib/format";

/* Small pieces shared by the analytics, customer, inventory and model screens. Everything here
   formats what the API sent; nothing is computed that the API did not. */

export interface Change {
  previous: number | null;
  delta: number | null;
  pct: number | null;
}

/** "+12.3%" against the comparison period, or nothing when there is none. With `from`, the
    comparison period's own value too ("from 3.2%"), as the insights quote it. */
export function ChangeText({
  change,
  invert = false,
  from,
}: {
  change?: Change | null;
  invert?: boolean;
  from?: (previous: number) => string;
}) {
  if (!change || change.pct == null) return null;
  const good = invert ? change.pct < 0 : change.pct > 0;
  const tone = change.pct === 0 ? "text-smoke" : good ? "text-moss" : "text-crimson";
  return (
    <>
      <span className={`ml-1.5 text-[13px] font-semibold ${tone}`}>
        {change.pct > 0 ? "+" : ""}
        {change.pct.toFixed(1)}%
      </span>
      {from && change.previous != null && (
        <span className="ml-1.5 text-[13px] font-normal text-smoke">from {from(change.previous)}</span>
      )}
    </>
  );
}

export const money = (minor: number | null | undefined, currency: string) =>
  minor == null ? "—" : formatMoney(minor, currency);
export const pct = (fraction: number | null | undefined) => formatPercent(fraction);
export const num = (n: number | null | undefined, digits = 0) =>
  n == null ? "—" : n.toLocaleString(undefined, { maximumFractionDigits: digits });
export const dec = (n: number | null | undefined, digits = 3) => (n == null ? "—" : n.toFixed(digits));

export interface Column<T> {
  key: string;
  label: ReactNode;
  render: (row: T) => ReactNode;
  numeric?: boolean;
  /** Sort key the API accepts; the header becomes a sort button. */
  sort?: string;
}

/** A ledger table, optionally sortable through the API (`sort` / `onSort`). */
export function Ledger<T>({
  label,
  rows,
  columns,
  rowKey,
  sort,
  descending,
  onSort,
  empty = "Nothing to show for this period.",
}: {
  label: string;
  rows: T[];
  columns: Column<T>[];
  rowKey: (row: T) => string;
  sort?: string;
  descending?: boolean;
  onSort?: (key: string) => void;
  empty?: string;
}) {
  if (rows.length === 0) return <p className="text-smoke">{empty}</p>;
  return (
    <div className="overflow-x-auto" tabIndex={0} role="region" aria-label={label}>
      <table className="ledger">
        <thead>
          <tr>
            {columns.map((c) => {
              const active = c.sort && c.sort === sort;
              return (
                <th
                  key={c.key}
                  className={c.numeric ? "text-right" : undefined}
                  aria-sort={active ? (descending ? "descending" : "ascending") : undefined}
                >
                  {c.sort && onSort ? (
                    <button type="button" onClick={() => onSort(c.sort!)} className="font-semibold underline-offset-4 hover:underline">
                      {c.label}
                      {active ? (descending ? " ↓" : " ↑") : ""}
                    </button>
                  ) : (
                    c.label
                  )}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={rowKey(row)}>
              {columns.map((c) => (
                <td key={c.key} className={c.numeric ? "text-right whitespace-nowrap" : undefined}>
                  {c.render(row)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Previous / next for an API-paged table. */
export function Pager({
  offset,
  limit,
  total,
  onPage,
}: {
  offset: number;
  limit: number;
  total: number;
  onPage: (offset: number) => void;
}) {
  if (total <= limit) return null;
  return (
    <div className="mt-4 flex items-center gap-3 text-[14px]">
      <button type="button" className="btn btn-sm btn-line" disabled={offset === 0} onClick={() => onPage(Math.max(0, offset - limit))}>
        Previous
      </button>
      <span className="text-smoke">
        {offset + 1}–{Math.min(offset + limit, total)} of {total.toLocaleString()}
      </span>
      <button type="button" className="btn btn-sm btn-line" disabled={offset + limit >= total} onClick={() => onPage(offset + limit)}>
        Next
      </button>
    </div>
  );
}

/** A row of toggle buttons in the dashboard's quick-range style. */
export function Toggle<V extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: V;
  options: Array<{ value: V; label: string }>;
  onChange: (v: V) => void;
}) {
  return (
    <div className="flex flex-wrap gap-1" role="group" aria-label={label}>
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          aria-pressed={o.value === value}
          onClick={() => onChange(o.value)}
          className={`btn px-3 whitespace-nowrap ${o.value === value ? "bg-ink text-white" : "bg-white hover:bg-ink hover:text-white"}`}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Limitations({ items }: { items?: string[] }) {
  if (!items?.length) return null;
  return (
    <ul className="space-y-1 text-[14px] text-smoke">
      {items.map((t) => (
        <li key={t}>· {t}</li>
      ))}
    </ul>
  );
}
