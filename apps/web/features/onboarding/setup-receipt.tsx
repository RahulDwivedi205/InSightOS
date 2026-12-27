import { Check } from "lucide-react";
import { SweepLink } from "@/components/ui";

export interface ReceiptLine {
  label: string;
  value: string | null;
}

/** Prints a line each time a step is finished, and totals up at the end. */
export function SetupReceipt({ lines, complete }: { lines: ReceiptLine[]; complete: boolean }) {
  const done = lines.filter((l) => l.value).length;
  return (
    <div className="receipt bg-white px-6 pt-6 font-mono text-[14px]" aria-live="polite">
      <p className="font-semibold">Store setup</p>
      <div className="rule-dash my-4" />
      <ol className="space-y-3">
        {lines.map((line) => (
          <li key={line.label} className="flex items-baseline justify-between gap-4">
            <span className={line.value ? "" : "text-smoke"}>{line.label}</span>
            {line.value ? (
              <span key={line.value} className="anim-print flex min-w-0 items-center gap-2 text-right font-semibold">
                <span className="truncate">{line.value}</span>
                <Check className="h-4 w-4 shrink-0 text-moss" aria-hidden="true" />
              </span>
            ) : (
              <span className="text-smoke">to do</span>
            )}
          </li>
        ))}
      </ol>
      <div className="rule-dash my-4" />
      <div className="flex items-end justify-between">
        <span>Done</span>
        <span className="figure text-[40px]">
          {done}/{lines.length}
        </span>
      </div>
      {complete && (
        <div className="mt-5 font-sans">
          <SweepLink href="/dashboard">Open the dashboard</SweepLink>
        </div>
      )}
    </div>
  );
}
