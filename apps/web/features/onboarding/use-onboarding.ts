import { useState } from "react";
import { apiListAll, apiRequest, type ImportRecord, type Store, type Workspace } from "@/lib/api";
import { saveStoreId, useSession } from "@/lib/session";
import { useAction } from "@/lib/use-action";
import { useQuery } from "@/lib/use-query";

export function useOnboarding() {
  const { token, storeId } = useSession();
  const action = useAction();
  const [message, setMessage] = useState<string | null>(null);
  const [picked, setPicked] = useState("");
  const [demo, setDemo] = useState<ImportRecord | null>(null);

  const list = useQuery<Workspace[]>(token ? `${token}|workspaces` : null, (signal) =>
    apiListAll<Workspace>("/workspaces", token, { signal })
  );
  const saved = useQuery<Store>(token && storeId ? `${token}|${storeId}` : null, (signal) =>
    apiRequest(`/stores/${storeId}`, token, { signal })
  );
  const workspaces = list.data ?? [];
  const store = saved.data;
  const selected =
    workspaces.find((w) => w.id === picked) ??
    workspaces.find((w) => w.id === store?.workspace_id) ??
    workspaces[0];

  const perform = (work: () => Promise<string>) => {
    setMessage(null);
    return action.run(async () => setMessage(await work()));
  };

  const createWorkspace = (name: string) =>
    perform(async () => {
      const workspace = await apiRequest<Workspace>("/workspaces", token, {
        method: "POST",
        body: JSON.stringify({ name }),
      });
      setPicked(workspace.id);
      await list.reload();
      return `Workspace "${workspace.name}" created.`;
    });

  const createStore = (values: { name: string; currency: string; timezone: string }) =>
    perform(async () => {
      if (!selected) throw new Error("Create or select a workspace first.");
      const created = await apiRequest<Store>("/stores", token, {
        method: "POST",
        body: JSON.stringify({ workspace_id: selected.id, ...values }),
      });
      setDemo(null);
      saveStoreId(created.id);
      return `Store "${created.name}" (${created.currency}, ${created.timezone}) created.`;
    });

  const loadDemo = () =>
    perform(async () => {
      if (!storeId) throw new Error("Create a store (INR) first before loading the demo dataset.");
      const imp = await apiRequest<ImportRecord>(`/stores/${storeId}/demo-import`, token, {
        method: "POST",
      });
      setDemo(imp);
      await saved.reload();
      return `Demo dataset loaded (data_version ${imp.data_version}).`;
    });

  return {
    signedIn: Boolean(token) && !list.error,
    workspaces,
    selected,
    pickWorkspace: setPicked,
    store,
    demo,
    hasOrders: Boolean(demo) || Boolean(store && store.data_version > 0),
    message,
    error: action.error ?? list.error,
    busy: action.busy,
    createWorkspace,
    createStore,
    loadDemo,
  };
}
