"use client";

import { DrawersArt } from "@/components/graphics/illustrations";
import { ConnectNotice } from "@/components/layout/connect-notice";
import { Notice, PageHeader } from "@/components/ui";
import { GUEST_READ_ONLY, useIsGuest } from "@/lib/use-me";
import { ImportList } from "./import-list";
import { Retention } from "./retention";
import { StoreForm } from "./store-form";
import { Team } from "./team";
import { useSettings } from "./use-settings";

export function Settings() {
  const { data, error, message, busy, saveStore, removeImport, deleteWorkspace } = useSettings();
  const guest = useIsGuest();

  function confirmRemove(id: string) {
    if (window.confirm("Remove this import and recompute store metrics?")) removeImport(id);
  }

  function confirmDelete(workspaceId: string) {
    const sure = window.confirm(
      "Permanently delete this workspace and all its stores? This cannot be undone."
    );
    if (sure) deleteWorkspace(workspaceId);
  }

  return (
    <>
      <PageHeader copy="white" title="Settings" art={<DrawersArt />} artWidth="w-[210px] mr-14">
        Change your store&rsquo;s name and reporting timezone, invite your team, remove imports, or
        delete the workspace. Changes are recorded in the audit log.
      </PageHeader>

      {error && <Notice tone="error">{error}</Notice>}
      {message && <Notice tone="success">{message}</Notice>}
      <ConnectNotice>There is no store in this browser yet. Set one up to manage it here.</ConnectNotice>

      {guest && <Notice tone="info">{GUEST_READ_ONLY} Store settings, the team, imports and the workspace are shown read-only.</Notice>}
      {data && (
        <>
          {/* Keyed by version, so after a save or a conflict the form shows the stored values. */}
          {!guest && <StoreForm key={`${data.store.id}-${data.store.version}`} store={data.store} busy={busy} onSave={saveStore} />}
          {!guest && <Team workspaceId={data.store.workspace_id} />}
          <ImportList imports={data.imports} busy={busy} onRemove={guest ? undefined : confirmRemove} />
        </>
      )}
      <Retention />
      {data && !guest && (
        <section className="flex flex-wrap items-center justify-between gap-6 rounded-panel bg-pink p-5 sm:p-7">
          <div className="max-w-xl">
            <h2 className="title text-[21px]">Delete this workspace</h2>
            <p className="mt-1.5 text-[15px] leading-relaxed">
              Access ends immediately and all of the workspace&rsquo;s records are scheduled for
              removal.
            </p>
          </div>
          <button type="button" disabled={busy} onClick={() => confirmDelete(data.store.workspace_id)} className="btn btn-danger">
            Delete Workspace
          </button>
        </section>
      )}
    </>
  );
}
