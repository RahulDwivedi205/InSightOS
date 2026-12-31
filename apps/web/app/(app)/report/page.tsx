import type { Metadata } from "next";
import { Report } from "@/features/analytics/report";

export const metadata: Metadata = { title: "Sales report" };

export default function Page() {
  return <Report />;
}
