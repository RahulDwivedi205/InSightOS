import { useState } from "react";
import { ApiError, apiRequest, type ImportRecord, type Page, type Store } from "@/lib/api";
import { saveStoreId, useSession } from "@/lib/session";
import { useAction } from "@/lib/use-action";
import { useQuery } from "@/lib/use-query";

interface SettingsData {
  store: Store;
  imports: ImportRecord[];
}

export const CONFLICT_MESSAGE =
  "Someone else changed this store while you were editing. The form now shows their version: review it and save your change again.";

export function useSettings() {
  const { token, storeId } = useSession();
  const [message, setMessage] = useState<string | null>(null);
  const action = useAction();

  const query = useQuery<SettingsData>(
    token && storeId ? `${token}|${storeId}` : null,
    async (signal) => {
      const [store, imports] = await Promise.all([
        apiRequest<Store>(`/stores/${storeId}`, token, { signal }),
        apiRequest<Page<ImportRecord>>(`/stores/${storeId}/imports?limit=100`, token, { signal }),
      ]);
      return { store, imports: imports.items };
    }
  );

  const perform = (work: () => Promise<string>) => {
    setMessage(null);
    return action.run(async () => setMessage(await work()));
  };

  /** Saves with the version the form was loaded from; a concurrent edit makes the API refuse
      (409) instead of silently overwriting it, and the form reloads the other person's version. */
  const saveStore = (name: string, timezone: string, version: number) =>
    perform(async () => {
      try {
        const store = await apiRequest<Store>(`/stores/${storeId}`, token, {
          method: "PATCH",
          body: JSON.stringify({ name, timezone, version }),
        });
        await query.reload();
        return `Store updated (data_version v${store.data_version}).`;
      } catch (err) {
        if (err instanceof ApiError && err.code === "edit_conflict") {
          await query.reload();
          throw new Error(CONFLICT_MESSAGE);
        }
        throw err;
      }
    });

  const removeImport = (id: string) =>
    perform(async () => {
      await apiRequest(`/imports/${id}`, token, { method: "DELETE" });
      await query.reload();
      return "Import removed and aggregates recomputed.";
    });

  const deleteWorkspace = (id: string) =>
    perform(async () => {
      await apiRequest(`/workspaces/${id}`, token, { method: "DELETE" });
      saveStoreId(null);
      return "Workspace deleted.";
    });

  return {
    data: query.data,
    error: action.error ?? query.error,
    message,
    busy: action.busy,
    saveStore,
    removeImport,
    deleteWorkspace,
  };
}
