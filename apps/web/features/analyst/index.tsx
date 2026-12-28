"use client";

import { useEffect, useRef, useState } from "react";
import { PrinterArt } from "@/components/graphics/illustrations";
import { ConnectNotice } from "@/components/layout/connect-notice";
import { Notice, PageHeader, SweepButton } from "@/components/ui";
import { AnswerSlip } from "./answer-slip";
import { useAnalyst } from "./use-analyst";

const SUGGESTED_QUESTIONS = [
  "What were net sales from 2026-12-01 to 2026-12-03?",
  "Why did net sales change?",
  "What are the top products?",
  "What is the demand forecast?",
  "Which products should I restock?",
  "What was my profit?",
];

export function Analyst() {
  const { connected, exchanges, ask, busy, rate, error } = useAnalyst();
  const [question, setQuestion] = useState("");
  const last = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (exchanges.length > 0) last.current?.scrollIntoView({ block: "nearest" });
  }, [exchanges.length, busy]);

  async function submit(text: string) {
    setQuestion("");
    if (!(await ask(text))) setQuestion(text);
  }

  return (
    <>
      <PageHeader copy="carbon" title={<>Ask the<br />analyst</>} art={<PrinterArt printing={busy} />}>
        Ask about your store in plain English, follow-ups included. Every number comes from a
        read-only query and is checked before you see it, shown with its evidence and limits.
      </PageHeader>

      <ConnectNotice>
        The analyst answers from your store&rsquo;s own data. Set up a store and import some orders
        first.
      </ConnectNotice>

      <section aria-label="Conversation" className="space-y-8" aria-live="polite">
        {exchanges.map((x, i) => (
          <div key={x.id} ref={i === exchanges.length - 1 ? last : undefined} className="scroll-mb-64 space-y-4">
            <h2 className="title max-w-[24ch] text-[clamp(26px,3.6vw,42px)] break-words">{x.question}</h2>
            {x.answer ? (
              <AnswerSlip
                answer={x.answer}
                feedback={x.feedback}
                onRate={(value) => rate(x.answer!.message_id, value)}
              />
            ) : (
              <div role="status" className="receipt w-[250px] bg-white px-6 pt-6">
                <p className="font-mono text-[14px]">Looking it up</p>
                <div className="mt-3 h-1.5 overflow-hidden bg-ink/10">
                  <div className="anim-pulse h-full bg-signal" />
                </div>
              </div>
            )}
          </div>
        ))}
      </section>

      {error && <Notice tone="error">{error}</Notice>}

      <section aria-label="Ask a question" className="panel-offset sticky bottom-4 z-20 rounded-panel bg-white p-4 sm:p-5">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            submit(question);
          }}
          className="flex gap-2"
        >
          <label htmlFor="question" className="sr-only">
            Your question
          </label>
          <input
            id="question"
            type="text"
            maxLength={2000}
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Ask about sales, orders, products, forecasts or alerts"
            className="input h-12 min-w-0 text-[16px]"
          />
          <SweepButton type="submit" disabled={busy || !question.trim() || !connected}>
            {busy ? "Thinking..." : "Ask"}
          </SweepButton>
        </form>
        <div className={`mt-3 flex gap-2 ${exchanges.length ? "overflow-x-auto pb-1" : "flex-wrap"}`}>
          {SUGGESTED_QUESTIONS.map((text) => (
            <button
              key={text}
              type="button"
              disabled={busy || !connected}
              onClick={() => submit(text)}
              className={`rounded-control bg-paper px-3 py-2 text-left text-[14px] font-medium transition-colors enabled:hover:bg-ink enabled:hover:text-white disabled:opacity-50 ${
                exchanges.length ? "shrink-0 whitespace-nowrap" : ""
              }`}
            >
              {text}
            </button>
          ))}
        </div>
      </section>
    </>
  );
}
