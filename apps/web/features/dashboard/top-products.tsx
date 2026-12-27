import { Panel } from "@/components/ui";
import { formatMoney } from "@/lib/format";
import type { RankedProduct } from "./types";

export function TopProducts({ products, currency }: { products: RankedProduct[]; currency: string }) {
  const max = Math.max(...products.map((p) => p.net_sales_minor), 1);
  return (
    <Panel title="Top products">
      {products.length === 0 ? (
        <p className="text-smoke">No product sales in this period.</p>
      ) : (
        <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Top products">
          <table className="ledger">
            <thead>
              <tr>
                <th>Product</th>
                <th>SKU</th>
                <th>Category</th>
                <th className="text-right">Units</th>
                <th className="text-right">Net sales</th>
              </tr>
            </thead>
            <tbody>
              {products.map((p) => (
                <tr key={p.sku}>
                  <td className="min-w-[170px]">
                    <span className="font-semibold">{p.name}</span>
                    <span className="mt-2 block h-2 bg-ink/7" aria-hidden="true">
                      <span
                        className="block h-full rounded-r-[4px] bg-signal"
                        style={{ width: `${(Math.max(0, p.net_sales_minor) / max) * 100}%` }}
                      />
                    </span>
                  </td>
                  <td className="font-mono text-[14px] whitespace-nowrap">{p.sku}</td>
                  <td className="text-smoke">{p.category}</td>
                  <td className="text-right">{p.units}</td>
                  <td className="text-right font-semibold whitespace-nowrap">
                    {formatMoney(p.net_sales_minor, currency)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}
