import { useState } from "react";
import { apiListAll, apiRequest, type Invitation, type Member, type Role, type Workspace } from "@/lib/api";
import { fetchMe } from "@/lib/auth";
import { saveStoreId, useSession } from "@/lib/session";
import { useAction } from "@/lib/use-action";
import { useQuery } from "@/lib/use-query";

interface TeamData {
  me: string;
  role: Role;
  members: Member[];
  invitations: Invitation[];
}

/** Members and invitations of a workspace. Only owners see invitations and can change the team. */
export function useTeam(workspaceId: string) {
  const { token } = useSession();
  const action = useAction();
  const [message, setMessage] = useState<string | null>(null);
  const [shareLink, setShareLink] = useState<string | null>(null);
  const base = `/workspaces/${workspaceId}`;

  const query = useQuery<TeamData>(token ? `${token}|team|${workspaceId}` : null, async (signal) => {
    const [me, workspaces, members] = await Promise.all([
      fetchMe(token, signal),
      apiListAll<Workspace>("/workspaces", token, { signal }),
      apiListAll<Member>(`${base}/members`, token, { signal }),
    ]);
    const role = (workspaces.find((w) => w.id === workspaceId)?.role ?? "viewer") as Role;
    const invitations = role === "owner" ? await apiListAll<Invitation>(`${base}/invitations`, token, { signal }) : [];
    return { me: me.id, role, members, invitations };
  });

  const perform = (work: () => Promise<string>) => {
    setMessage(null);
    return action.run(async () => {
      setMessage(await work());
      await query.reload();
    });
  };

  const invite = (email: string, role: "editor" | "viewer") =>
    perform(async () => {
      const created = await apiRequest<Invitation>(`${base}/invitations`, token, {
        method: "POST",
        body: JSON.stringify({ email, role }),
      });
      setShareLink(created.accept_url ?? null);
      return `Invitation sent to ${created.email} as ${created.role}.`;
    });

  const revoke = (id: string) =>
    perform(async () => {
      await apiRequest(`${base}/invitations/${id}`, token, { method: "DELETE" });
      setShareLink(null);
      return "Invitation withdrawn.";
    });

  const changeRole = (userId: string, role: Role) =>
    perform(async () => {
      await apiRequest(`${base}/members/${encodeURIComponent(userId)}`, token, {
        method: "PATCH",
        body: JSON.stringify({ role }),
      });
      return `Role changed to ${role}.`;
    });

  const remove = (userId: string) =>
    perform(async () => {
      await apiRequest(`${base}/members/${encodeURIComponent(userId)}`, token, { method: "DELETE" });
      if (userId === query.data?.me) {
        saveStoreId(null); // left the workspace: its store is no longer ours
        return "You left the workspace.";
      }
      return "Member removed.";
    });

  return {
    data: query.data,
    error: action.error ?? query.error,
    message,
    shareLink,
    busy: action.busy,
    invite,
    revoke,
    changeRole,
    remove,
  };
}
