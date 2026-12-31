"use client";

import Link from "next/link";
import { ConnectNotice } from "@/components/layout/connect-notice";
import { Notice, Tag } from "@/components/ui";
import { useStoreData } from "./use-store-data";

export interface Insight {
  rank: number;
  kind: string;
  priority: "high" | "medium" | "low";
  title: string;
  detail: string;
  suggested_action: string | null;
  caveat: string | null;
  evidence: { screen?: string; [k: string]: unknown };
}

interface Insights {
  available: boolean;
  reason?: string;
  period?: { start: string; end_exclusive: string };
  compared_with?: { start: string; end_exclusive: string };
  insights: Insight[];
  method?: string;
}

const SCREENS: Record<string, string> = {
  customers: "/customers",
  inventory: "/inventory",
  alerts: "/alerts",
};
const LINK_PARAMS = ["start", "end", "compare", "category", "region", "granularity", "sort", "focus"] as const;

/**
 * Where "See the figures" goes. For an analytics screen the link carries the insight's own section,
 * period, comparison and filters, so the destination shows the same numbers (and keeps them on a
 * refresh, since the analytics screen keeps its address in step).
 */
export function insightHref(evidence: Insight["evidence"]): string | undefined {
  const screen = evidence.screen;
  if (!screen) return undefined;
  if (screen.startsWith("analytics/")) {
    const q = new URLSearchParams({ section: screen.slice("analytics/".length) });
    for (const name of LINK_PARAMS) {
      const v = evidence[name];
      if (typeof v === "string" && v) q.set(name, v);
    }
    return `/analytics?${q.toString()}`;
  }
  return SCREENS[screen];
}

export function InsightsFeed() {
  const { data, error } = useStoreData<Insights>("/insights");
  return (
    <>
      <header>
        <h1 className="headline text-[clamp(44px,7vw,88px)]">Insights</h1>
        {data?.period && data.compared_with && (
          <p className="mt-3 text-[15px] text-smoke">
            {data.period.start} to {data.period.end_exclusive} (end exclusive) against {data.compared_with.start} to{" "}
            {data.compared_with.end_exclusive}. {data.method}
          </p>
        )}
      </header>
      {error && <Notice tone="error">{error}</Notice>}
      <ConnectNotice>Load some orders and InsightOS will point out what changed.</ConnectNotice>
      {data && !data.available && <Notice tone="info">{data.reason}</Notice>}
      {data?.available && data.insights.length === 0 && (
        <Notice tone="success">Nothing crossed a materiality threshold in the last 28 days.</Notice>
      )}
      {data?.available && data.insights.length > 0 && (
        <ol className="space-y-4">
          {data.insights.map((i) => {
            const href = insightHref(i.evidence);
            return (
              <li key={`${i.kind}-${i.rank}`} className="rounded-panel bg-white p-5 sm:p-7">
                <div className="flex flex-wrap items-center gap-3">
                  <Tag tone={i.priority === "high" ? "solid" : i.priority === "medium" ? "warn" : "neutral"}>{i.priority}</Tag>
                  <h2 className="title text-[21px]">{i.title}</h2>
                </div>
                <p className="mt-3 text-[16px] leading-relaxed">{i.detail}</p>
                {i.suggested_action && <p className="mt-2 text-[15px]"><strong className="font-semibold">Next step:</strong> {i.suggested_action}</p>}
                {i.caveat && <p className="mt-2 text-[14px] text-smoke">{i.caveat}</p>}
                {href && (
                  <Link href={href} className="mt-3 inline-block text-[15px] font-semibold underline underline-offset-4">
                    See the figures
                  </Link>
                )}
              </li>
            );
          })}
        </ol>
      )}
    </>
  );
}
