import type { Metadata } from "next";
import { Analyst } from "@/features/analyst";

export const metadata: Metadata = { title: "AI Analyst" };

export default function Page() {
  return <Analyst />;
}
