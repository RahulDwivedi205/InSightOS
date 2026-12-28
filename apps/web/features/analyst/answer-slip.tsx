import { ThumbsDown, ThumbsUp } from "lucide-react";
import { EvidenceCard } from "./evidence";
import type { Answer } from "./use-analyst";

const RATINGS = [
  { value: 1, label: "Helpful", Icon: ThumbsUp, on: "bg-moss text-white" },
  { value: -1, label: "Not helpful", Icon: ThumbsDown, on: "bg-crimson text-white" },
] as const;

/** An answer, printed: the statement, then what it leaves out, then the queries behind it. */
export function AnswerSlip({
  answer,
  feedback,
  onRate,
}: {
  answer: Answer;
  feedback?: 1 | -1;
  onRate: (value: 1 | -1) => void;
}) {
  return (
    <article className="receipt anim-print max-w-[640px] space-y-5 bg-white px-6 pt-7 text-ink sm:px-8">
      <p className="text-[20px] leading-snug font-medium whitespace-pre-wrap">{answer.answer}</p>
      {answer.limitations.length > 0 && (
        <p className="bg-canary px-4 py-3 text-[15px] leading-snug">
          <strong>Limitations:</strong> {answer.limitations.join(" ")}
        </p>
      )}
      {answer.evidence.map((ev, i) => (
        <EvidenceCard key={ev.query_id ?? i} evidence={ev} />
      ))}
      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-dashed border-ink/40 pt-4">
        <span className="text-[13px] break-all text-smoke">
          {answer.engine === "claude" ? "Answered by Claude, checked against your data" : "Rule-based answer"}
          {" · "}Status: {answer.status}, trace <span className="font-mono">{answer.trace_id}</span>
        </span>
        <div className="flex gap-2">
          {RATINGS.map(({ value, label, Icon, on }) => (
            <button
              key={value}
              type="button"
              aria-pressed={feedback === value}
              onClick={() => onRate(value)}
              className={`btn btn-sm ${feedback === value ? on : "btn-line"}`}
            >
              <Icon className="h-4 w-4" aria-hidden="true" />
              {label}
            </button>
          ))}
        </div>
      </div>
    </article>
  );
}
