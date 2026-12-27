import { apiRequest, type ImportRecord } from "@/lib/api";

export type JobStatus = "queued" | "processing" | "succeeded" | "failed";

export interface JobRecord {
  id: string;
  type: string;
  status: JobStatus;
  progress: number;
  attempts: number;
  max_attempts: number;
  payload: Record<string, unknown>;
  result: Record<string, unknown> | null;
  error_code: string | null;
  error_message: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

/** Response of POST /imports/{id}/validate and /confirm. job is null when nothing was queued. */
export interface ImportJobResponse {
  import: ImportRecord;
  job: JobRecord | null;
}

export class JobFailedError extends Error {
  constructor(public readonly job: JobRecord) {
    super(job.error_message ?? `Background job failed (${job.error_code ?? "unknown"}).`);
    this.name = "JobFailedError";
  }
}

const TERMINAL: ReadonlySet<JobStatus> = new Set(["succeeded", "failed"]);

export function isJobDone(job: JobRecord): boolean {
  return TERMINAL.has(job.status);
}

/**
 * Poll GET /jobs/{id} until the job finishes. Resolves with the succeeded job, rejects with
 * JobFailedError when it failed, or with an Error on timeout (the job may still finish later).
 * Backs off from 500 ms to 3 s so long imports do not hammer the API.
 */
export async function waitForJob(
  job: JobRecord,
  token: string,
  opts: { timeoutMs?: number; onProgress?: (job: JobRecord) => void; signal?: AbortSignal } = {}
): Promise<JobRecord> {
  const { timeoutMs = 10 * 60_000, onProgress, signal } = opts;
  const deadline = Date.now() + timeoutMs;
  let current = job;
  let delay = 500;

  while (!isJobDone(current)) {
    if (signal?.aborted) throw new DOMException("Polling aborted", "AbortError");
    if (Date.now() > deadline) {
      throw new Error("Still processing in the background. Check back in a moment.");
    }
    await new Promise((resolve) => setTimeout(resolve, delay));
    delay = Math.min(delay * 1.5, 3000);
    current = await apiRequest<JobRecord>(`/jobs/${current.id}`, token, { signal });
    onProgress?.(current);
  }

  if (current.status === "failed") throw new JobFailedError(current);
  return current;
}

export function describeJob(job: JobRecord): string {
  const label: Record<string, string> = {
    "import.validate": "Validating files",
    "import.commit": "Committing import",
    "forecast.run": "Training forecast",
    "anomaly.detect": "Scanning for anomalies",
    "store.refresh": "Refreshing forecasts and alerts",
  };
  const name = label[job.type] ?? job.type;
  if (job.status === "queued") {
    return job.attempts > 0 ? `${name}: retrying (attempt ${job.attempts + 1})…` : `${name}: queued…`;
  }
  if (job.status === "processing") return `${name}… ${job.progress}%`;
  return name;
}
