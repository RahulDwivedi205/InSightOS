import { useState } from "react";
import { apiRequest, type ImportRecord, type Page } from "@/lib/api";
import { waitForJob, type ImportJob } from "@/lib/jobs";
import { useSession } from "@/lib/session";
import { useAction } from "@/lib/use-action";
import { useQuery } from "@/lib/use-query";

export const FILE_KINDS = ["orders", "order_items", "products", "refunds"] as const;
export type FileKind = (typeof FILE_KINDS)[number];
export type FileSet = Partial<Record<FileKind, File>>;

const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

/** Hosts such as Vercel reject request bodies over 4.5 MB, so every file goes up in parts of
    at most 4 MiB (the API's PART_MAX_BYTES), then the API assembles and checks it. */
const PART_BYTES = 4 * 1024 * 1024;

async function sha256Hex(file: File): Promise<string | undefined> {
  if (!globalThis.crypto?.subtle) return undefined; // only over HTTPS or on localhost
  const digest = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

async function uploadFile(importId: string, kind: FileKind, file: File, token: string) {
  if (file.size === 0) throw new Error(`${file.name} is empty.`);
  const parts = Math.ceil(file.size / PART_BYTES);
  for (let index = 0; index < parts; index++) {
    await apiRequest(`/imports/${importId}/files/${kind}/parts/${index}`, token, {
      method: "PUT",
      headers: { "Content-Type": "application/octet-stream" },
      body: file.slice(index * PART_BYTES, (index + 1) * PART_BYTES),
    });
  }
  await apiRequest(`/imports/${importId}/files/${kind}/complete`, token, {
    method: "POST",
    body: JSON.stringify({ filename: file.name, parts, sha256: await sha256Hex(file) }),
  });
}

export function useImportHistory() {
  const { token, storeId } = useSession();
  const path = token && UUID.test(storeId) ? `/stores/${storeId}/imports` : null;
  return useQuery<ImportRecord[]>(path && `${token}|${path}`, async (signal) =>
    (await apiRequest<Page<ImportRecord>>(`${path}?limit=100`, token, { signal })).items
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
      for (const kind of kinds) await uploadFile(created.id, kind, files[kind]!, token);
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
