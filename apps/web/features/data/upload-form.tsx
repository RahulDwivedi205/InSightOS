import { useState } from "react";
import { Check, FileUp } from "lucide-react";
import { Panel, SweepButton, TextField } from "@/components/ui";
import { saveStoreId, useSession } from "@/lib/session";
import { FILE_KINDS, type FileSet } from "./use-imports";

export function UploadForm({ busy, onUpload }: { busy: boolean; onUpload: (files: FileSet) => void }) {
  const { storeId } = useSession();
  const [files, setFiles] = useState<FileSet>({});
  return (
    <Panel title="Upload CSV files">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          onUpload(files);
        }}
      >
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {FILE_KINDS.map((kind) => {
            const file = files[kind];
            return (
              <label
                key={kind}
                className={`file-sheet relative flex min-h-[118px] flex-col justify-between p-4 transition-[translate,background-color] duration-300 focus-within:outline-2 focus-within:outline-signal hover:-translate-y-1 sm:min-h-[190px] ${
                  file ? "bg-mint" : "bg-paper hover:bg-canary-wash"
                }`}
              >
                <span className="font-mono text-[16px] font-semibold">{kind}.csv</span>
                <span className="flex items-end justify-between gap-3">
                  <span className="text-[14px] break-all">{file ? file.name : "Choose or drop a file"}</span>
                  {file ? (
                    <Check className="h-6 w-6 shrink-0" aria-hidden="true" />
                  ) : (
                    <FileUp className="h-6 w-6 shrink-0" aria-hidden="true" />
                  )}
                </span>
                <input
                  type="file"
                  accept=".csv,text/csv"
                  aria-label={`${kind}.csv`}
                  onChange={(e) => setFiles((prev) => ({ ...prev, [kind]: e.target.files?.[0] }))}
                  className="absolute inset-0 h-full w-full cursor-pointer opacity-0"
                />
              </label>
            );
          })}
        </div>
        <div className="mt-6 flex flex-wrap items-end justify-between gap-5">
          <SweepButton type="submit" disabled={busy}>
            {busy ? "Processing..." : "Upload & Validate"}
          </SweepButton>
          <TextField
            id="store-id"
            label="Store ID"
            value={storeId}
            onChange={(e) => saveStoreId(e.target.value)}
            placeholder="Store UUID"
            className="w-full sm:w-[340px]"
            inputClassName="font-mono text-[13px]"
          />
        </div>
      </form>
    </Panel>
  );
}
