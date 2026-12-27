import { Panel } from "@/components/ui";
import type { ImportRecord } from "@/lib/api";
import { importCount, ImportStatus } from "./import-status";

export function ImportHistory({ imports }: { imports: ImportRecord[] }) {
  return (
    <Panel title="Import history">
      {imports.length === 0 ? (
        <p className="text-smoke">No imports yet for this store.</p>
      ) : (
        <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Import history">
          <table className="ledger">
            <thead>
              <tr>
                <th>Created</th>
                <th>Status</th>
                <th className="text-right">Orders</th>
                <th className="text-right">Items</th>
                <th className="text-right">Data version</th>
              </tr>
            </thead>
            <tbody>
              {imports.map((imp) => (
                <tr key={imp.id}>
                  <td className="whitespace-nowrap">{new Date(imp.created_at).toLocaleString()}</td>
                  <td>
                    <ImportStatus status={imp.status} />
                  </td>
                  <td className="text-right">{importCount(imp, "orders")}</td>
                  <td className="text-right">{importCount(imp, "order_items")}</td>
                  <td className="text-right">v{imp.data_version}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}
