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
  /** When the run was saved (older API versions leave it out). */
  created_at?: string | null;
  data_version?: number;
  metrics: ForecastMetrics;
  points: ForecastPoint[];
}

export type Calibration = "calibrated" | "uncalibrated" | "none";

/**
 * Whether the run has a calibrated 80% interval: the model said so (`calibrated_80_interval`) AND
 * every point actually carries both bounds. Independent of eligibility: an eligible model can still
 * lack a calibrated interval (too few backtest residuals, coverage outside 70-90%).
 */
export function calibrationOf(run: ForecastRun): Calibration {
  if (run.points.length === 0) return "none";
  const banded = run.points.every((p) => p.lower_units != null && p.upper_units != null);
  return run.metrics.calibrated_80_interval === true && banded ? "calibrated" : "uncalibrated";
}

/** The horizon a saved run was made for (its own setting, or its number of days). */
export const savedHorizon = (run: ForecastRun) => run.metrics.horizon_days ?? run.points.length;
