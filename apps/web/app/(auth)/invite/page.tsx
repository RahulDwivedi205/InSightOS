import type { Metadata } from "next";
import { AcceptInvite } from "@/features/auth/accept-invite";

export const metadata: Metadata = { title: "Join a workspace", referrer: "no-referrer" };

export default function Page() {
  return <AcceptInvite />;
}
