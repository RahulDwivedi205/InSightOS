import { Panel } from "@/components/ui";

const LONGEST = 180;
const RULES = [
  { what: "Raw CSV uploads in quarantine storage", days: 30, text: "30 days" },
  { what: "Full workspace deletion target, including backup expiry", days: 30, text: "Within 30 days" },
  { what: "AI Analyst chat sessions and messages", days: 90, text: "90 days" },
  { what: "Security and data-management audit events", days: 180, text: "180 days" },
];

/** Every retention period on one scale, like paper pulled to length. */
export function Retention() {
  return (
    <Panel title="How long data is kept">
      <dl className="space-y-5">
        {RULES.map((rule) => (
          <div key={rule.what}>
            <div className="flex items-baseline justify-between gap-6 text-[15px]">
              <dt>{rule.what}</dt>
              <dd className="font-semibold whitespace-nowrap">{rule.text}</dd>
            </div>
            <div className="mt-2 h-3 bg-ink/7" aria-hidden="true">
              <div className="h-full rounded-r-[4px] bg-ink" style={{ width: `${(rule.days / LONGEST) * 100}%` }} />
            </div>
          </div>
        ))}
      </dl>
    </Panel>
  );
}
