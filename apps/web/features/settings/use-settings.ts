import { useState } from "react";
import { apiRequest, type ImportRecord, type Store } from "@/lib/api";
import { saveStoreId, useSession } from "@/lib/session";
import { useAction } from "@/lib/use-action";
import { useQuery } from "@/lib/use-query";

interface SettingsData {
  store: Store;
  imports: ImportRecord[];
}

export function useSettings() {
  const { token, storeId } = useSession();
  const [message, setMessage] = useState<string | null>(null);
  const action = useAction();

  const query = useQuery<SettingsData>(
    token && storeId ? `${token}|${storeId}` : null,
    async (signal) => {
      const [store, imports] = await Promise.all([
        apiRequest<Store>(`/stores/${storeId}`, token, { signal }),
        apiRequest<ImportRecord[]>(`/stores/${storeId}/imports`, token, { signal }),
      ]);
      return { store, imports };
    }
  );

  const perform = (work: () => Promise<string>) => {
    setMessage(null);
    return action.run(async () => setMessage(await work()));
  };

  const saveStore = (name: string, timezone: string) =>
    perform(async () => {
      const store = await apiRequest<Store>(`/stores/${storeId}`, token, {
        method: "PATCH",
        body: JSON.stringify({ name, timezone }),
      });
      await query.reload();
      return `Store updated (data_version v${store.data_version}).`;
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
