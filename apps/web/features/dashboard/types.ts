export interface Metrics {
  gross_sales_minor: number;
  discount_minor: number;
  refunded_minor: number;
  net_sales_minor: number;
  orders: number;
  aov_minor: number | null;
  units: number;
}

export interface Kpis {
  data_version: number;
  currency: string;
  timezone: string;
  start: string;
  end_exclusive: string;
  coverage: string;
  refunds_available: boolean;
  metrics: Metrics;
  definitions: Record<string, string>;
}

export interface DayPoint extends Metrics {
  date: string;
  coverage_status: string;
}

export interface RankedProduct {
  sku: string;
  name: string;
  category: string;
  net_sales_minor: number;
  gross_sales_minor: number;
  units: number;
  orders: number;
}

export interface Filters {
  start: string;
  end: string;
  category: string;
}

export interface DashboardData {
  kpis: Kpis;
  points: DayPoint[];
  products: RankedProduct[];
  categories: string[];
}
