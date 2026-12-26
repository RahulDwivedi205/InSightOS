import { RoutePlaceholder } from "@/components/route-placeholder";

export default function DataPage() {
  return (
    <RoutePlaceholder
      title="Data & CSV Imports"
      step="Coming in Step 3"
      description="Upload orders, order items, products, and optional refunds CSVs with column mapping, row-level validation errors, and idempotent commit."
    />
  );
}
