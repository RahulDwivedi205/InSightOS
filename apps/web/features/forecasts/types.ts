export type ScopeType = "store" | "category" | "sku";
export type Horizon = 7 | 14 | 30;

export interface ForecastPoint {
  forecast_date: string;
  point_units: number;
  lower_units: number | null;
  upper_units: number | null;
}

export interface ForecastMetrics {
  eligible?: boolean;
  observations?: number;
  nonzero_days?: number;
  horizon_days?: number;
  wape?: number | null;
  baseline_wape?: number | null;
  strongest_baseline?: string;
  strongest_baseline_label?: string;
  interval_coverage?: number | null;
  mae?: number | null;
  signed_bias?: number | null;
  calibrated_80_interval?: boolean;
  limitations?: string[];
}

export interface ForecastRun {
  run_id: string | null;
  algorithm: string | null;
  version?: string;
  cutoff_date?: string;
  data_version?: number;
  metrics: ForecastMetrics;
  points: ForecastPoint[];
}
