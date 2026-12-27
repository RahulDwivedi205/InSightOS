export interface WaterfallStep {
  key: string;
  label: React.ReactNode;
  value: number;
  text: string;
  /** Deductions hang from the running total; totals start at zero. */
  kind: "total" | "minus";
  strong?: boolean;
}

/** Shows how a gross figure becomes a net one, one line at a time. */
export function Waterfall({ steps }: { steps: WaterfallStep[] }) {
  const max = Math.max(...steps.map((s) => Math.abs(s.value)), 1);
  let running = 0;
  return (
    <dl className="space-y-4">
      {steps.map((step) => {
        const start = step.kind === "total" ? 0 : Math.max(0, running - step.value);
        running = step.kind === "total" ? step.value : running - step.value;
        const width = (n: number) => `${Math.min(100, (Math.max(0, n) / max) * 100)}%`;
        return (
          <div key={step.key}>
            <div className="flex items-end justify-between gap-4">
              <dt className={step.strong ? "text-[16px] font-semibold" : "text-[14px]"}>{step.label}</dt>
              <dd
                className={`figure whitespace-nowrap ${step.strong ? "text-[30px]" : "text-[19px]"}`}
              >
                {step.kind === "minus" && "−"}
                {step.text}
              </dd>
            </div>
            <div className="mt-1.5 h-3 bg-ink/7" aria-hidden="true">
              <div
                className={`h-full rounded-r-[4px] transition-[margin,width] duration-500 ${
                  step.kind === "minus" ? "hatch text-signal" : step.strong ? "bg-signal" : "bg-ink"
                }`}
                style={{ marginLeft: width(start), width: width(step.value) }}
              />
            </div>
          </div>
        );
      })}
    </dl>
  );
}
