import { apiRequest, ApiError, type ImportRecord } from "./api";

/* Imports, forecasts and anomaly scans run as background jobs: the API answers 202 with a job,
   and the screen polls it until the work is done. */

export type JobStatus = "queued" | "processing" | "succeeded" | "failed";

export interface Job {
  id: string;
  type: string;
  status: JobStatus;
  progress: number;
  attempts: number;
  max_attempts: number;
  result: Record<string, unknown> | null;
  error_code: string | null;
  error_message: string | null;
}

/** What POST /imports/{id}/validate and /confirm return. job is null when nothing was queued. */
export interface ImportJob {
  import: ImportRecord;
  job: Job | null;
}

const done = (job: Job) => job.status === "succeeded" || job.status === "failed";

/**
 * Wait for a job to finish. Resolves with the succeeded job and throws when it failed, so a
 * failure shows up as an error like any other request. Polls quickly at first, then backs off.
 */
export async function waitForJob(
  job: Job,
  token: string,
  { signal, timeoutMs = 10 * 60_000 }: { signal?: AbortSignal; timeoutMs?: number } = {}
): Promise<Job> {
  const deadline = Date.now() + timeoutMs;
  let current = job;
  let delay = 400;
  while (!done(current)) {
    if (Date.now() > deadline) {
      throw new ApiError("This is still running in the background. Check back in a minute.", 0);
    }
    await new Promise((resolve) => setTimeout(resolve, delay));
    if (signal?.aborted) throw new DOMException("Stopped waiting", "AbortError");
    delay = Math.min(delay * 1.5, 3000);
    current = await apiRequest<Job>(`/jobs/${current.id}`, token, { signal });
  }
  if (current.status === "failed") {
    throw new ApiError(current.error_message ?? "The background job failed. Try again.", 0);
  }
  return current;
}
