import { Panel } from "@/components/ui";
import { ImportStatus, importCount } from "@/features/data/import-status";
import type { ImportRecord } from "@/lib/api";
import { plural } from "@/lib/format";

export function ImportList({
  imports,
  busy,
  onRemove,
}: {
  imports: ImportRecord[];
  busy: boolean;
  /** Left out for a read-only visitor: no remove buttons. */
  onRemove?: (id: string) => void;
}) {
  return (
    <Panel title="Imports">
      {imports.length === 0 ? (
        <p className="text-smoke">No imports recorded for this store.</p>
      ) : (
        <ul>
          {imports.map((imp) => (
            <li key={imp.id} className="flex min-h-[70px] flex-wrap items-center justify-between gap-3 border-t border-line py-3">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
                  <span className="font-semibold">{new Date(imp.created_at).toLocaleString()}</span>
                  <ImportStatus status={imp.status} />
                  <span className="text-[14px] text-smoke">
                    {plural(importCount(imp, "orders"), "order")}, v{imp.data_version}
                  </span>
                </div>
                <span className="font-mono text-[12px] break-all text-smoke">{imp.id}</span>
              </div>
              {onRemove && imp.status !== "canceled" && (
                <button type="button" disabled={busy} onClick={() => onRemove(imp.id)} className="btn btn-sm btn-danger">
                  Remove Import
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}
