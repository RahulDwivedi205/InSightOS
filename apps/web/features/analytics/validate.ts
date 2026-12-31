import type { CustomersSection, OrdersSection, Overview, ProductsSection, Revenue, Section } from "./types";

/* Runtime checks on the analytics API's answers. Each section has its own shape, and a screen
   must never render one section's answer with another's view (that was a client-side crash).
   A check fails loudly with a message instead of letting a view read a field that isn't there. */

export interface SectionData {
  overview: Overview;
  revenue: Revenue;
  customers: CustomersSection;
  products: ProductsSection;
  orders: OrdersSection;
}

/** An answer tagged with the section it was fetched for, so views can't be handed the wrong one. */
export type Tagged = { [S in Section]: { section: S; data: SectionData[S] } }[Section];

type Json = Record<string, unknown>;
const isObj = (v: unknown): v is Json => typeof v === "object" && v !== null && !Array.isArray(v);
const isArr = Array.isArray;
const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const isStr = (v: unknown): v is string => typeof v === "string";

function context(d: Json): boolean {
  return (
    isStr(d.currency) &&
    isStr(d.timezone) &&
    isObj(d.period) &&
    isStr(d.period.start) &&
    isStr(d.period.end_exclusive) &&
    (d.comparison === null || isObj(d.comparison)) &&
    (d.data_range === null || isObj(d.data_range)) &&
    isObj(d.filters) &&
    isArr(d.filters.categories) &&
    isArr(d.filters.regions) &&
    isObj(d.available) &&
    isArr(d.limitations)
  );
}

const changes = (d: Json) => d.changes === null || d.changes === undefined || isObj(d.changes);

const CHECKS: { [S in Section]: (d: Json) => boolean } = {
  overview: (d) => isObj(d.metrics) && isNum(d.metrics.net_sales_minor) && isNum(d.metrics.orders) && changes(d),
  revenue: (d) =>
    isArr(d.series) &&
    isArr(d.by_category) &&
    isObj(d.discount_impact) &&
    isObj(d.refund_impact) &&
    isObj(d.profit) &&
    (d.metrics === undefined || (isObj(d.metrics) && isNum(d.metrics.net_sales_minor))) &&
    changes(d),
  customers: (d) =>
    isObj(d.metrics) &&
    isObj(d.cohorts) &&
    isArr(d.cohorts.cohorts) &&
    isObj(d.value) &&
    isArr(d.segments) &&
    changes(d),
  products: (d) =>
    isObj(d.table) &&
    isArr(d.table.items) &&
    isNum(d.table.total) &&
    isNum(d.table.offset) &&
    isObj(d.concentration) &&
    isArr(d.underperforming) &&
    isArr(d.highest_return_rates),
  orders: (d) =>
    isObj(d.metrics) &&
    isArr(d.status) &&
    isArr(d.regions) &&
    isArr(d.basket_sizes) &&
    isArr(d.series) &&
    changes(d),
};

const LABELS: Record<Section, string> = {
  overview: "overview",
  revenue: "revenue",
  customers: "customer",
  products: "product",
  orders: "order",
};

/** Is `data` a well-formed answer for `section`? (A tag from the API must match when present.) */
export function isSectionData<S extends Section>(section: S, data: unknown): data is SectionData[S] {
  if (!isObj(data) || !context(data)) return false;
  if (data.section !== undefined && data.section !== section) return false;
  return CHECKS[section](data);
}

/** The answer tagged with its section, or an error that says which figures could not be read. */
export function tagSection<S extends Section>(section: S, data: unknown): Tagged {
  if (!isSectionData(section, data)) {
    throw new Error(`The ${LABELS[section]} figures came back in an unexpected format. Try again in a moment.`);
  }
  return { section, data } as Tagged;
}
