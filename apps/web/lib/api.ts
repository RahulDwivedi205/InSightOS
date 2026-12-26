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
      // ignore non-json error
    }
    throw new Error(errMsg);
  }

  return (await res.json()) as T;
}
