import type { Metadata } from "next";
import { Forecasts } from "@/features/forecasts";

export const metadata: Metadata = { title: "Forecasts" };

export default function Page() {
  return <Forecasts />;
}
