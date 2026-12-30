import { useState } from "react";
import { Notice, Panel, SelectField, TextField } from "@/components/ui";
import type { Member, Role } from "@/lib/api";
import { useTeam } from "./use-team";

const ROLE_HELP: Record<Role, string> = {
  owner: "Everything, including the team, imports removal and deleting the workspace",
  editor: "Upload data, run forecasts and alerts, edit store settings",
  viewer: "Read dashboards, forecasts and alerts, ask the analyst",
};
const ROLES: Role[] = ["owner", "editor", "viewer"];

export function Team({ workspaceId }: { workspaceId: string }) {
  const { data, error, message, shareLink, busy, invite, revoke, changeRole, remove } = useTeam(workspaceId);
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<"editor" | "viewer">("viewer");
  const isOwner = data?.role === "owner";

  function confirmRemove(member: Member) {
    const self = member.user_id === data?.me;
    const question = self
      ? "Leave this workspace? You will lose access to its stores."
      : `Remove ${member.email ?? "this member"} from the workspace?`;
    if (window.confirm(question)) remove(member.user_id);
  }

  return (
    <Panel title="Team" aside={data && <span className="text-[14px] text-smoke">You are {data.role}</span>}>
      {error && <Notice tone="error">{error}</Notice>}
      {message && (
        <Notice tone="success">
          {message}
          {shareLink && (
            <span className="mt-2 block text-[14px]">
              If email isn&rsquo;t set up, share this link with them:{" "}
              <code className="break-all font-mono text-[12px]">{shareLink}</code>
            </span>
          )}
        </Notice>
      )}

      {isOwner && (
        <form
          aria-label="Invite a teammate"
          onSubmit={(e) => {
            e.preventDefault();
            invite(email.trim(), role).then((ok) => ok && setEmail(""));
          }}
          className="mt-4 grid items-end gap-4 sm:grid-cols-[1.4fr_1fr_auto]"
        >
          <TextField id="invite-email" label="Invite by Email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          <SelectField
            id="invite-role"
            label="Role"
            value={role}
            onChange={(e) => setRole(e.target.value as "editor" | "viewer")}
            options={[
              { value: "viewer", label: "Viewer" },
              { value: "editor", label: "Editor" },
            ]}
          />
          <button type="submit" disabled={busy} className="btn btn-dark justify-self-start">
            Send Invite
          </button>
        </form>
      )}

      <ul className="mt-5" aria-label="Members">
        {data?.members.map((m) => (
          <li key={m.user_id} className="flex min-h-[62px] flex-wrap items-center justify-between gap-3 border-t border-line py-3">
            <div className="min-w-0">
              <span className="font-semibold">{m.email ?? m.display_name ?? m.user_id}</span>
              {m.user_id === data.me && <span className="ml-2 text-[14px] text-smoke">(you)</span>}
              <p className="text-[13px] text-smoke">{ROLE_HELP[m.role]}</p>
            </div>
            <div className="flex items-center gap-3">
              {isOwner ? (
                <SelectField
                  id={`role-${m.user_id}`}
                  label={`Role for ${m.email ?? m.user_id}`}
                  hideLabel
                  value={m.role}
                  disabled={busy}
                  onChange={(e) => changeRole(m.user_id, e.target.value as Role)}
                  options={ROLES.map((r) => ({ value: r, label: r[0].toUpperCase() + r.slice(1) }))}
                />
              ) : (
                <span className="text-[14px] capitalize">{m.role}</span>
              )}
              {(isOwner || m.user_id === data.me) && (
                <button type="button" disabled={busy} onClick={() => confirmRemove(m)} className="btn btn-sm btn-danger">
                  {m.user_id === data.me ? "Leave" : "Remove"}
                </button>
              )}
            </div>
          </li>
        ))}
      </ul>

      {isOwner && data && data.invitations.length > 0 && (
        <>
          <h3 className="mt-6 text-[16px] font-semibold">Pending invitations</h3>
          <ul aria-label="Pending invitations">
            {data.invitations.map((inv) => (
              <li key={inv.id} className="flex flex-wrap items-center justify-between gap-3 border-t border-line py-3">
                <span>
                  {inv.email} <span className="text-[14px] text-smoke">as {inv.role}</span>
                  {inv.status === "expired" && <span className="ml-2 text-[14px] text-crimson">expired</span>}
                </span>
                <button type="button" disabled={busy} onClick={() => revoke(inv.id)} className="btn btn-sm">
                  Withdraw
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
    </Panel>
  );
}
