export type AlertStatus = "open" | "acknowledged" | "dismissed";

export interface AlertItem {
  id: string;
  event_date: string;
  scope_type: string;
  scope_key: string;
  metric: string;
  observed: number;
  expected: number;
  score: number;
  severity: "low" | "medium" | "high";
  status: AlertStatus;
  /** Found when scanning older history: shown for context, not raised as a new alert. */
  is_backfill?: boolean;
  evidence: {
    rule?: string;
    direction?: string;
    deviation_pct?: number | null;
    lookback_samples?: number;
    robust_z?: number;
    data_quality?: string[];
    top_contributors?: Array<{ sku: string; units: number; net_sales_minor: number }>;
    note?: string;
  };
}

const METRIC_LABELS: Record<string, string> = { net_sales_minor: "Net sales", units: "Units sold" };
export const metricLabel = (metric: string) => METRIC_LABELS[metric] ?? metric;
