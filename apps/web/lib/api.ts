export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1";

export interface HealthResponse {
  status: string;
  service: string;
  request_id: string;
}

export interface Workspace {
  id: string;
  name: string;
  role: string;
  created_at: string;
}

export interface Store {
  id: string;
  workspace_id: string;
  name: string;
  currency: string;
  timezone: string;
  data_version: number;
  created_at: string;
}

export interface ValidationErrorItem {
  file: string;
  row: number;
  code: string;
  field: string;
  message: string;
}

export interface ImportRecord {
  id: string;
  workspace_id: string;
  store_id: string;
  status: string;
  data_version: number;
  counts: {
    orders?: number;
    order_items?: number;
    products?: number;
    refunds?: number;
    errors?: number;
    validation_errors?: ValidationErrorItem[];
    [key: string]: unknown;
  };
  mapping: Record<string, unknown>;
  created_at: string;
}

export interface KpiMetrics {
  gross_sales_minor: number;
  discount_minor: number;
  refunded_minor: number;
  net_sales_minor: number;
  orders: number;
  aov_minor: number | null;
  units: number;
}

export interface KpiResponse {
  data_version: number;
  currency: string;
  timezone: string;
  start: string;
  end_exclusive: string;
  category: string | null;
  coverage: string;
  refunds_available: boolean;
  metrics: KpiMetrics;
  definitions: Record<string, string>;
  request_id?: string;
}

export interface TimeseriesPoint {
  date: string;
  gross_sales_minor: number;
  discount_minor: number;
  refunded_minor: number;
  net_sales_minor: number;
  orders: number;
  units: number;
  aov_minor: number | null;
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

export interface ForecastPoint {
  forecast_date: string;
  point_units: number;
  lower_units: number | null;
  upper_units: number | null;
}

export interface ForecastRunResponse {
  run_id: string | null;
  algorithm: string | null;
  version?: string;
  cutoff_date?: string;
  data_version?: number;
  metrics: {
    eligible?: boolean;
    observations?: number;
    nonzero_days?: number;
    horizon_days?: number;
    wape?: number | null;
    baseline_wape?: number | null;
    mae?: number | null;
    signed_bias?: number | null;
    calibrated_80_interval?: boolean;
    limitations?: string[];
  };
  points: ForecastPoint[];
}

export interface AnomalyItem {
  id: string;
  event_date: string;
  scope_type: string;
  scope_key: string;
  metric: string;
  observed: number;
  expected: number;
  score: number;
  severity: "low" | "medium" | "high";
  status: "open" | "acknowledged" | "dismissed";
  evidence: {
    rule?: string;
    direction?: string;
    deviation_pct?: number | null;
    lookback_samples?: number;
    mad?: number;
    top_contributors?: Array<{ sku: string; units: number; net_sales_minor: number }>;
    note?: string;
  };
}

export interface EvidenceCard {
  tool: string;
  query_id?: string;
  data_version?: number;
  [key: string]: unknown;
}

export interface AnalystSessionItem {
  id: string;
  title: string;
  created_at: string;
}

export interface AnalystMessageResponse {
  message_id: string;
  answer: string;
  evidence: EvidenceCard[];
  limitations: string[];
  status: string;
  trace_id: string;
}

export interface AnalystHistoryMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  evidence: EvidenceCard[];
  trace_id: string | null;
  created_at: string;
}

export async function fetchApiHealth(): Promise<HealthResponse | null> {
  try {
    const res = await fetch(`${API_BASE_URL}/health`, { cache: "no-store" });
    if (!res.ok) return null;
    return (await res.json()) as HealthResponse;
  } catch {
    return null;
  }
}

export async function apiRequest<T>(
  path: string,
  token: string,
  options: RequestInit = {}
): Promise<T> {
  const headers = new Headers(options.headers);
  headers.set("Authorization", `Bearer ${token}`);
  if (!(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(`${API_BASE_URL}${path}`, {
    ...options,
    headers,
  });

  if (!res.ok) {
    let errMsg = `Request failed (${res.status})`;
    try {
      const errBody = await res.json();
      errMsg = errBody.message ?? errBody.detail ?? errMsg;
    } catch {
      // ignore non-json error body
    }
    throw new Error(errMsg);
  }

  return (await res.json()) as T;
}
