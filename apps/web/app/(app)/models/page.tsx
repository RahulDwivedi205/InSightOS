import type { Metadata } from "next";
import { ModelPerformance } from "@/features/intelligence/models";

export const metadata: Metadata = { title: "Models" };

export default function Page() {
  return <ModelPerformance />;
}
