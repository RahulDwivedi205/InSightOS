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

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number
  ) {
    super(message);
  }
}

export const errorMessage = (err: unknown) =>
  err instanceof Error ? err.message : "Something went wrong. Try again.";

interface FieldError {
  loc?: Array<string | number>;
  msg?: string;
}

/** The API sends its own `message`; FastAPI's validation errors arrive as a `detail` list. */
function readError(body: { message?: unknown; detail?: unknown }, status: number): string {
  if (status === 401) return "Your session has expired. Log in again to carry on.";
  if (typeof body.message === "string") return body.message;
  if (typeof body.detail === "string") return body.detail;
  if (Array.isArray(body.detail)) {
    return (body.detail as FieldError[])
      .map((d) => `${String(d.loc?.at(-1) ?? "Request").replaceAll("_", " ")}: ${d.msg ?? "invalid"}`)
      .join(". ");
  }
  return `Request failed (${status})`;
}

async function send(path: string, token: string, options: RequestInit): Promise<Response> {
  const headers = new Headers(options.headers);
  headers.set("Authorization", `Bearer ${token}`);
  if (options.body && !(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  let res: Response;
  try {
    res = await fetch(`${API_BASE_URL}${path}`, { ...options, headers });
  } catch (err) {
    if (options.signal?.aborted) throw err;
    throw new ApiError("Can't reach the InsightOS API. Check that it's running, then try again.", 0);
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new ApiError(readError(body ?? {}, res.status), res.status);
  }
  return res;
}

export async function apiRequest<T>(
  path: string,
  token: string,
  options: RequestInit = {}
): Promise<T> {
  return (await (await send(path, token, options)).json()) as T;
}

export async function apiDownload(path: string, token: string, filename: string): Promise<void> {
  const blob = await (await send(path, token, {})).blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}

export function queryString(params: Record<string, string | undefined>): string {
  const entries = Object.entries(params).filter((e): e is [string, string] => Boolean(e[1]));
  return new URLSearchParams(entries).toString();
}
