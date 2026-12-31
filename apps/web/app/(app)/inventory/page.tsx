import type { Metadata } from "next";
import { Inventory } from "@/features/intelligence/inventory";

export const metadata: Metadata = { title: "Inventory" };

export default function Page() {
  return <Inventory />;
}
