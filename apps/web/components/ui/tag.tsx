import type { ReactNode } from "react";

type TagTone = "neutral" | "good" | "warn" | "bad" | "solid";
const TAG: Record<TagTone, string> = {
  neutral: "bg-paper-2 text-ink",
  good: "bg-moss-wash text-moss",
  warn: "bg-amber-wash text-amber",
  bad: "bg-crimson-wash text-crimson",
  solid: "bg-crimson text-white",
};

export function Tag({ tone = "neutral", children }: { tone?: TagTone; children: ReactNode }) {
  return (
    <span
      className={`inline-flex items-center rounded-[6px] px-2 py-1 text-[13px] leading-none font-semibold whitespace-nowrap ${TAG[tone]}`}
    >
      {children}
    </span>
  );
}

export function importTone(status: string): TagTone {
  if (status === "succeeded") return "good";
  if (status.startsWith("awaiting")) return "warn";
  if (status === "failed") return "bad";
  return "neutral";
}
