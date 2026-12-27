"use client";

import { useEffect, useState } from "react";
import { apiRequest } from "@/lib/api";

interface EvidenceCard {
  tool: string;
  query_id?: string;
  data_version?: number;
  [key: string]: unknown;
}

interface AnalystTurn {
  id: string;
  role: "user" | "assistant";
  content: string;
  evidence?: EvidenceCard[];
  limitations?: string[];
  status?: string;
  trace_id?: string;
  feedback?: number;
}

const SUGGESTED_QUESTIONS = [
  "What were net sales from 2026-12-01 to 2026-12-03?",
  "Why did net sales change?",
  "What are the top products?",
  "What is the demand forecast?",
  "Which products should I restock?",
  "What was my profit?",
];

export default function AnalystPage() {
  const [token, setToken] = useState("");
  const [storeId, setStoreId] = useState("");
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<AnalystTurn[]>([]);
  const [question, setQuestion] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setToken(window.localStorage.getItem("insightos_token") ?? "");
    setStoreId(window.localStorage.getItem("insightos_store_id") ?? "");
  }, []);

  async function ensureSession(): Promise<string> {
    if (sessionId) return sessionId;
    const sess = await apiRequest<{ id: string }>(`/stores/${storeId}/chat/sessions`, token, {
      method: "POST",
      body: JSON.stringify({ title: "Analyst Session" }),
    });
    setSessionId(sess.id);
    return sess.id;
  }

  async function handleAsk(qText: string) {
    const trimmed = qText.trim();
    if (!trimmed || !token || !storeId) return;
    setError(null);
    setBusy(true);
    setQuestion("");

    const tempUserId = `u_${Date.now()}`;
    setMessages((prev) => [...prev, { id: tempUserId, role: "user", content: trimmed }]);

    try {
      const sid = await ensureSession();
      const res = await apiRequest<{
        message_id: string;
        answer: string;
        evidence: EvidenceCard[];
        limitations: string[];
        status: string;
        trace_id: string;
      }>(`/chat/sessions/${sid}/messages`, token, {
        method: "POST",
        body: JSON.stringify({ question: trimmed }),
      });

      setMessages((prev) => [
        ...prev,
        {
          id: res.message_id,
          role: "assistant",
          content: res.answer,
          evidence: res.evidence,
          limitations: res.limitations,
          status: res.status,
          trace_id: res.trace_id,
        },
      ]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to get analyst response.");
    } finally {
      setBusy(false);
    }
  }

  async function handleFeedback(messageId: string, rating: 1 | -1) {
    try {
      await apiRequest(`/chat/messages/${messageId}/feedback`, token, {
        method: "POST",
        body: JSON.stringify({ rating }),
      });
      setMessages((prev) =>
        prev.map((m) => (m.id === messageId ? { ...m, feedback: rating } : m))
      );
    } catch {
      // ignore feedback error
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Grounded AI Analyst</h1>
        <p className="mt-1 text-sm text-slate-600">
          Ask business questions in plain English. Every numeric answer is backed by read-only
          metric tools, query IDs, and explicit limitations.
        </p>
      </div>

      {/* Suggested Questions */}
      <div className="flex flex-wrap gap-2">
        {SUGGESTED_QUESTIONS.map((sq) => (
          <button
            key={sq}
            type="button"
            disabled={busy || !token || !storeId}
            onClick={() => handleAsk(sq)}
            className="rounded-full border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            {sq}
          </button>
        ))}
      </div>

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          {error}
        </div>
      )}

      {/* Chat Thread */}
      <div className="space-y-4 rounded-xl border border-slate-200 bg-white p-6 min-h-[320px]">
        {messages.length === 0 ? (
          <p className="text-sm text-slate-500">
            Select a suggested question above or type your own question below.
          </p>
        ) : (
          messages.map((msg) => (
            <div
              key={msg.id}
              className={`rounded-lg p-4 ${
                msg.role === "user"
                  ? "ml-auto max-w-2xl bg-slate-900 text-white"
                  : "max-w-3xl border border-slate-200 bg-slate-50 text-slate-900"
              }`}
            >
              <div className="text-sm whitespace-pre-wrap">{msg.content}</div>

              {msg.role === "assistant" && (
                <div className="mt-3 space-y-2 border-t border-slate-200 pt-3">
                  {msg.limitations && msg.limitations.length > 0 && (
                    <div className="rounded bg-amber-50 px-3 py-2 text-xs text-amber-900">
                      <strong>Limitations:</strong> {msg.limitations.join(" ")}
                    </div>
                  )}

                  {msg.evidence && msg.evidence.length > 0 && (
                    <div className="space-y-1.5">
                      <div className="text-xs font-semibold text-slate-500">Evidence</div>
                      {msg.evidence.map((ev, idx) => (
                        <pre
                          key={idx}
                          className="overflow-x-auto rounded bg-white p-2.5 text-xs text-slate-700 border border-slate-200"
                        >
                          {JSON.stringify(ev, null, 2)}
                        </pre>
                      ))}
                    </div>
                  )}

                  <div className="flex items-center justify-between text-xs text-slate-500 pt-1">
                    <span>
                      Status: {msg.status} • Trace: {msg.trace_id}
                    </span>
                    <div className="flex gap-2">
                      <button
                        type="button"
                        onClick={() => handleFeedback(msg.id, 1)}
                        className={`rounded border px-2 py-0.5 ${
                          msg.feedback === 1
                            ? "border-emerald-600 bg-emerald-50 text-emerald-700"
                            : "border-slate-300 hover:bg-white"
                        }`}
                      >
                        Helpful
                      </button>
                      <button
                        type="button"
                        onClick={() => handleFeedback(msg.id, -1)}
                        className={`rounded border px-2 py-0.5 ${
                          msg.feedback === -1
                            ? "border-red-600 bg-red-50 text-red-700"
                            : "border-slate-300 hover:bg-white"
                        }`}
                      >
                        Not helpful
                      </button>
                    </div>
                  </div>
                </div>
              )}
            </div>
          ))
        )}
      </div>

      {/* Input Form */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          handleAsk(question);
        }}
        className="flex gap-3"
      >
        <input
          type="text"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="Ask about revenue, orders, product rankings, forecasts, or alerts..."
          className="w-full rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm"
        />
        <button
          type="submit"
          disabled={busy || !question.trim() || !token || !storeId}
          className="rounded-lg bg-slate-900 px-5 py-2.5 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
        >
          {busy ? "Thinking..." : "Ask"}
        </button>
      </form>
    </div>
  );
}
