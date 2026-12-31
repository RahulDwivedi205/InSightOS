"use client";

import { PipelineArt, type PipelineStage } from "@/components/graphics/illustrations";
import { Notice, PageHeader } from "@/components/ui";
import type { ImportRecord } from "@/lib/api";
import { GUEST_READ_ONLY, useIsGuest } from "@/lib/use-me";
import { ImportHistory } from "./import-history";
import { UploadForm } from "./upload-form";
import { useImportFlow, useImportHistory } from "./use-imports";
import { ValidationPreview } from "./validation-preview";

function stageOf(imp: ImportRecord | null, busy: boolean): PipelineStage {
  if (busy) return "checking";
  if (imp?.status === "failed") return "errors";
  if (imp?.status === "awaiting_confirmation") return "ready";
  if (imp?.status === "succeeded") return "committed";
  return "idle";
}

export function DataImports() {
  const history = useImportHistory();
  const flow = useImportFlow(history.reload);
  const guest = useIsGuest();
  return (
    <>
      <PageHeader
        copy="mint"
        title={
          <>
            Data &<br />
            imports
          </>
        }
        art={<PipelineArt stage={stageOf(flow.active, flow.busy)} />}
      >
        Upload your CSV files, check the preview for row-level errors, then commit. Nothing reaches
        your figures until you confirm.
      </PageHeader>
      {(flow.error ?? history.error) && <Notice tone="error">{flow.error ?? history.error}</Notice>}
      {guest ? (
        <Notice tone="info">{GUEST_READ_ONLY} The import history below shows how the demo store was loaded.</Notice>
      ) : (
        <UploadForm busy={flow.busy} onUpload={flow.upload} />
      )}
      {!guest && flow.active && (
        <ValidationPreview imp={flow.active} busy={flow.busy} onConfirm={flow.confirm} />
      )}
      <ImportHistory imports={history.data ?? []} />
    </>
  );
}
