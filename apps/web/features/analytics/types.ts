import type { Change } from "./parts";

export type Section = "overview" | "revenue" | "customers" | "products" | "orders";
export type Compare = "previous" | "yoy" | "none";
export type Granularity = "day" | "week" | "month";

export interface AnalyticsFilters {
  start: string;
  end: string;
  category: string;
  region: string;
  compare: Compare;
  granularity: Granularity;
}

export interface Totals {
  gross_sales_minor: number;
  discount_minor: number;
  refunded_minor: number;
  net_sales_minor: number;
  orders: number;
  units: number;
  aov_minor: number | null;
  units_per_order: number | null;
  lines_per_order: number | null;
  discount_rate: number | null;
  refund_rate: number | null;
  refunded_order_rate: number | null;
  return_rate: number | null;
  returned_units: number;
  orders_placed: number;
  canceled_orders: number;
  cancellation_rate: number | null;
  gross_profit_minor: number | null;
  gross_margin: number | null;
  cost_coverage: number | null;
  customers: number | null;
  new_customers: number | null;
  returning_customers: number | null;
  repeat_purchase_rate: number | null;
  identified_order_share: number | null;
}

export interface Context {
  /** Which section answered (older API versions leave it out). */
  section?: Section;
  currency: string;
  timezone: string;
  data_version: number;
  period: { start: string; end_exclusive: string; category?: string | null; region?: string | null };
  comparison: { start: string; end_exclusive: string } | null;
  data_range: { first: string; last: string } | null;
  filters: { categories: string[]; regions: string[] };
  available: { costs: boolean; regions: boolean; customers: boolean; inventory: boolean };
  limitations: string[];
}

export interface CategoryRow {
  category: string;
  net_sales_minor: number;
  share_of_net: number | null;
  orders: number;
  units: number;
  refund_rate: number | null;
  return_rate: number | null;
  gross_margin: number | null;
  previous_net_sales_minor: number | null;
  growth_pct: number | null;
}

export interface SeriesPoint {
  period_start: string;
  gross_sales_minor: number;
  discount_minor: number;
  refunded_minor: number;
  net_sales_minor: number;
  orders: number;
  units: number;
  aov_minor: number | null;
  new_customers: number | null;
  gross_profit_minor: number | null;
}

export interface ProductRow {
  sku: string;
  name: string;
  category: string;
  net_sales_minor: number;
  units: number;
  orders: number;
  return_rate: number | null;
  refunded_minor: number;
  share_of_net: number | null;
  gross_margin: number | null;
  growth_pct: number | null;
  previous_net_sales_minor: number | null;
  stock_on_hand: number | null;
}

export interface Overview extends Context {
  metrics: Totals;
  changes: Record<string, Change> | null;
  retention_rate: number | null;
}

export interface Revenue extends Context {
  /** The period's headline, which the series and category rows add up to. */
  metrics?: Pick<Totals, "net_sales_minor" | "gross_sales_minor" | "discount_minor" | "refunded_minor" | "orders" | "units" | "aov_minor">;
  changes?: Record<string, Change> | null;
  series: SeriesPoint[];
  previous_series: SeriesPoint[] | null;
  by_category: CategoryRow[];
  discount_impact: { discount_minor: number; discount_rate: number | null; discounted_order_rate: number | null };
  refund_impact: { refunded_minor: number; refund_rate: number | null; refunded_order_rate: number | null; returned_units: number; return_rate: number | null };
  profit: { gross_profit_minor: number | null; gross_margin: number | null; cost_coverage: number | null };
}

export interface CustomersSection extends Context {
  metrics: Pick<Totals, "customers" | "new_customers" | "returning_customers" | "repeat_purchase_rate" | "aov_minor" | "identified_order_share">;
  changes: Record<string, Change> | null;
  retention_rate: number | null;
  acquisition: Array<{ period_start: string; new_customers: number | null }>;
  cohorts: {
    available: boolean;
    partial_last_month?: boolean;
    cohorts: Array<{ cohort: string; customers: number; retention: Array<number | null> }>;
  };
  value: {
    available: boolean;
    customers?: number;
    avg_net_per_customer_minor?: number | null;
    median_net_per_customer_minor?: number | null;
    avg_orders_per_customer?: number | null;
  };
  segments: Array<{ segment: string; customers: number; share: number; monetary_minor: number }>;
}

export interface ProductsSection extends Context {
  table: { total: number; offset: number; limit: number; items: ProductRow[] };
  by_category: CategoryRow[];
  concentration: { selling_products: number; top_20pct_products: number; top_20pct_share: number | null };
  underperforming: ProductRow[];
  highest_return_rates: ProductRow[];
}

export interface OrdersSection extends Context {
  metrics: Pick<Totals, "orders" | "orders_placed" | "canceled_orders" | "cancellation_rate" | "units_per_order" | "lines_per_order" | "refunded_order_rate" | "aov_minor">;
  changes: Record<string, Change> | null;
  status: Array<{ status: string; orders: number; share: number | null }>;
  regions: Array<{ region: string; net_sales_minor: number; share_of_net: number | null; orders: number; customers: number | null; aov_minor: number | null; cancellation_rate: number | null; refund_rate: number | null }>;
  basket_sizes: Array<{ lines: string; orders: number; share: number | null }>;
  series: Array<{ period_start: string; orders: number; aov_minor: number | null }>;
}
