import { useState } from "react";
import { apiRequest, type ImportRecord } from "@/lib/api";
import { waitForJob, type ImportJob } from "@/lib/jobs";
import { useSession } from "@/lib/session";
import { useAction } from "@/lib/use-action";
import { useQuery } from "@/lib/use-query";

export const FILE_KINDS = ["orders", "order_items", "products", "refunds"] as const;
export type FileKind = (typeof FILE_KINDS)[number];
export type FileSet = Partial<Record<FileKind, File>>;

const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

export function useImportHistory() {
  const { token, storeId } = useSession();
  const path = token && UUID.test(storeId) ? `/stores/${storeId}/imports` : null;
  return useQuery<ImportRecord[]>(path && `${token}|${path}`, (signal) =>
    apiRequest(path!, token, { signal })
  );
}

/** Validation and commit run on the worker: wait for the job, then read the import back. A
    validation job that fails still leaves the row-level errors on the import, so show those. */
async function settle(started: ImportJob, token: string, keepFailedImport: boolean) {
  if (started.job) {
    try {
      await waitForJob(started.job, token);
    } catch (err) {
      if (!keepFailedImport) throw err;
    }
  }
  return apiRequest<ImportRecord>(`/imports/${started.import.id}`, token);
}

export function useImportFlow(onChanged: () => Promise<void>) {
  const { token, storeId } = useSession();
  const [active, setActive] = useState<ImportRecord | null>(null);
  const action = useAction();

  async function upload(files: FileSet) {
    const kinds = FILE_KINDS.filter((k) => files[k]);
    if (!token || !storeId) {
      return action.setError("Missing auth token or Store ID. Complete Onboarding first.");
    }
    if (kinds.length === 0) return action.setError("Select at least one CSV file to upload.");

    setActive(null);
    await action.run(async () => {
      const created = await apiRequest<ImportRecord>(`/stores/${storeId}/imports`, token, {
        method: "POST",
        headers: { "Idempotency-Key": `ui-${Date.now()}-${Math.random().toString(36).slice(2)}` },
        body: JSON.stringify({
          mode: "upsert",
          files: kinds.map((kind) => ({ kind, filename: files[kind]!.name })),
        }),
      });
      for (const kind of kinds) {
        const form = new FormData();
        form.append("file", files[kind]!);
        await apiRequest(`/imports/${created.id}/files/${kind}`, token, { method: "POST", body: form });
      }
      const validating = await apiRequest<ImportJob>(`/imports/${created.id}/validate`, token, {
        method: "POST",
      });
      setActive(validating.import);
      setActive(await settle(validating, token, true));
    });
    await onChanged();
  }

  async function confirm() {
    if (!active) return;
    await action.run(async () => {
      const committing = await apiRequest<ImportJob>(`/imports/${active.id}/confirm`, token, {
        method: "POST",
      });
      setActive(committing.import);
      setActive(await settle(committing, token, false));
    });
    await onChanged();
  }

  return { active, upload, confirm, busy: action.busy, error: action.error };
}
