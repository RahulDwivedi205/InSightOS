import type { Metadata } from "next";
import { DataImports } from "@/features/data";

export const metadata: Metadata = { title: "Data & Imports" };

export default function Page() {
  return <DataImports />;
}
