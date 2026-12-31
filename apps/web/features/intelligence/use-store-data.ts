import { apiRequest } from "@/lib/api";
import { useSession } from "@/lib/session";
import { useQuery } from "@/lib/use-query";

/** GET one store endpoint (the path after /stores/{id}), reloaded when the store or path changes. */
export function useStoreData<T>(path: string) {
  const { token, storeId } = useSession();
  const connected = Boolean(token && storeId);
  const url = `/stores/${storeId}${path}`;
  const query = useQuery<T>(connected ? `${token}|${url}` : null, (signal) => apiRequest<T>(url, token, { signal }), {
    keepPrevious: true,
  });
  return { ...query, connected };
}
