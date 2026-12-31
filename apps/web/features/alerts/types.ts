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
    /** Rate monitors: where the change was concentrated, by region / category / product. */
    contributors?: Record<string, Array<{ segment: string; observed: number; expected: number; share_of_change: number }>>;
    investigation_steps?: string[];
    baseline?: string;
    flagged_through?: string;
    note?: string;
  };
}

const METRIC_LABELS: Record<string, string> = {
  net_sales_minor: "Net sales",
  units: "Units sold",
  order_count: "Orders placed",
  cancellation_rate: "Cancellation rate",
  refund_rate: "Refund rate",
};
export const metricLabel = (metric: string) => METRIC_LABELS[metric] ?? metric;
