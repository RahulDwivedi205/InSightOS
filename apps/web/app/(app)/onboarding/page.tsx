import type { Metadata } from "next";
import { Onboarding } from "@/features/onboarding";

export const metadata: Metadata = { title: "Store setup" };

export default function Page() {
  return <Onboarding />;
}
