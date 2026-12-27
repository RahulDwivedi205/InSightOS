import { FigureStrip, Notice, Panel, SweepButton } from "@/components/ui";
import type { ImportRecord } from "@/lib/api";
import { plural } from "@/lib/format";
import { ImportStatus } from "./import-status";

export function ValidationPreview({
  imp,
  busy,
  onConfirm,
}: {
  imp: ImportRecord;
  busy: boolean;
  onConfirm: () => void;
}) {
  const { counts } = imp;
  const errors = counts.validation_errors ?? [];
  const skipped = Number(counts.skipped_order_items ?? 0) + Number(counts.skipped_refunds ?? 0);
  return (
    <Panel title="Validation preview" className="anim-rise" aside={<ImportStatus status={imp.status} />}>
      <FigureStrip
        items={[
          { label: "Orders", value: counts.orders ?? 0 },
          { label: "Order items", value: counts.order_items ?? 0 },
          { label: "Products", value: counts.products ?? 0 },
          { label: "Refunds", value: counts.refunds ?? 0 },
          { label: "Errors", value: counts.errors ?? 0, tone: counts.errors ? "bad" : undefined },
        ]}
      />

      {skipped > 0 && (
        <div className="mt-6">
          <Notice tone="warning">
            {plural(skipped, "row")} skipped because no matching order or line was found.
          </Notice>
        </div>
      )}

      {errors.length > 0 && (
        <div className="mt-8 overflow-x-auto" tabIndex={0} role="region" aria-label="Rows to fix">
          <table className="ledger text-[14px]">
            <thead>
              <tr>
                <th>File</th>
                <th>Row</th>
                <th>Field</th>
                <th>Message</th>
                <th>Code</th>
              </tr>
            </thead>
            <tbody>
              {errors.map((err, i) => (
                <tr key={i}>
                  <td className="font-mono whitespace-nowrap">{err.file}</td>
                  <td>{err.row}</td>
                  <td className="font-mono whitespace-nowrap">{err.field}</td>
                  <td className="min-w-[240px] font-medium text-crimson">{err.message}</td>
                  <td className="font-mono whitespace-nowrap text-smoke">{err.code}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {(counts.errors ?? 0) > errors.length && (
            <p className="mt-4 text-[14px] text-smoke">
              Showing the first {errors.length} of {counts.errors} errors.
            </p>
          )}
        </div>
      )}

      <div className="mt-7 flex flex-wrap items-center justify-between gap-4">
        <p className="text-[13px] break-all text-smoke">
          Import ID <span className="font-mono">{imp.id}</span>
        </p>
        {imp.status === "awaiting_confirmation" && (
          <SweepButton type="button" disabled={busy} onClick={onConfirm}>
            Confirm & Commit
          </SweepButton>
        )}
      </div>
    </Panel>
  );
}
