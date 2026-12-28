import { useEffect, useRef, useState } from "react";
import { apiRequest } from "@/lib/api";
import { useSession } from "@/lib/session";
import { useAction } from "@/lib/use-action";

export interface Evidence {
  tool: string;
  query_id?: string;
  data_version?: number;
  [key: string]: unknown;
}

export interface Answer {
  message_id: string;
  answer: string;
  evidence: Evidence[];
  limitations: string[];
  status: string;
  trace_id: string;
  /** "claude": written by Claude and checked against the evidence; "rules": the rule-based engine. */
  engine?: "claude" | "rules";
  model?: string | null;
}

export interface Exchange {
  id: string;
  question: string;
  answer?: Answer;
  feedback?: 1 | -1;
}

export function useAnalyst() {
  const { token, storeId } = useSession();
  const [exchanges, setExchanges] = useState<Exchange[]>([]);
  const asking = useAction();
  const rating = useAction();
  const chat = useRef<string | null>(null);
  const connected = Boolean(token && storeId);

  // A conversation belongs to one store; start a new one when the store changes.
  useEffect(() => {
    chat.current = null;
    setExchanges([]);
  }, [storeId]);

  /** Resolves to false when the question wasn't answered, so the caller can put the text back. */
  async function ask(text: string): Promise<boolean> {
    const question = text.trim();
    if (!question || !connected) return false;
    const id = `q-${Date.now()}`;
    setExchanges((prev) => [...prev, { id, question }]);
    const ok = await asking.run(async () => {
      if (!chat.current) {
        const session = await apiRequest<{ id: string }>(`/stores/${storeId}/chat/sessions`, token, {
          method: "POST",
          body: JSON.stringify({ title: "Analyst Session" }),
        });
        chat.current = session.id;
      }
      const answer = await apiRequest<Answer>(`/chat/sessions/${chat.current}/messages`, token, {
        method: "POST",
        body: JSON.stringify({ question }),
      });
      setExchanges((prev) => prev.map((x) => (x.id === id ? { ...x, answer } : x)));
    });
    if (!ok) setExchanges((prev) => prev.filter((x) => x.id !== id));
    return ok;
  }

  const rate = (messageId: string, value: 1 | -1) =>
    rating.run(async () => {
      await apiRequest(`/chat/messages/${messageId}/feedback`, token, {
        method: "POST",
        body: JSON.stringify({ rating: value }),
      });
      setExchanges((prev) =>
        prev.map((x) => (x.answer?.message_id === messageId ? { ...x, feedback: value } : x))
      );
    });

  return { connected, exchanges, ask, busy: asking.busy, rate, error: asking.error ?? rating.error };
}
