import type { Metadata } from "next";
import { InsightsFeed } from "@/features/intelligence/insights";

export const metadata: Metadata = { title: "Insights" };

export default function Page() {
  return <InsightsFeed />;
}
