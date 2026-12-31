"use client";

import { ConnectNotice } from "@/components/layout/connect-notice";
import { Notice, Panel, Tag } from "@/components/ui";
import { dec, Ledger, num, pct } from "@/features/analytics/parts";
import { useStoreData } from "./use-store-data";

interface Candidate { wape: number | null; mae: number | null; rmse: number | null; mase: number | null; bias: number | null; coverage: number | null }
interface Level {
  series: number;
  champion: string;
  strongest_baseline: string;
  promoted: boolean;
  gate_reasons: string[];
  calibrated: boolean;
  candidates: Record<string, Candidate>;
}
interface RunSummary { id: string; task: string; algorithm: string; version: string; created_at: string; cutoff_date: string; stale?: boolean }
interface ChurnModel { model: string; test: { roc_auc: number | null; pr_auc: number | null; f1: number | null; brier: number }; fit_seconds: number }

interface Performance {
  data_version: number;
  forecasting: { run: RunSummary; split?: { test_start: string; last_date: string }; levels: Record<string, Level> } | null;
  anomaly_detection: Record<string, { run: RunSummary; metrics: Record<string, unknown> }> | null;
  segmentation: { run: RunSummary; report: { customers: number; comparison: { kmeans_silhouette: number | null; rules_silhouette: number | null; adjusted_rand_index: number }; kmeans: { chosen_k: number } } } | null;
  churn: { run: RunSummary; report: { champion: string; models: ChurnModel[]; rows: Record<string, number>; validation: string } } | null;
  market_basket: { run: RunSummary; report: { transactions: number; candidate_pairs: number; significant_pairs: number } } | null;
  history: RunSummary[];
  offline_benchmarks: string;
}

export function ModelPerformance() {
  const { data, error } = useStoreData<Performance>("/model-performance");
  return (
    <>
      <header>
        <h1 className="headline text-[clamp(44px,7vw,88px)]">Models</h1>
        <p className="mt-3 max-w-[70ch] text-[15px] text-smoke">
          Every model&rsquo;s evaluation for this store, exactly as recorded when it ran. Nothing here is estimated: a
          model that has not run says so. Forecasts are scored on a locked latest 20% of dates; churn on a later
          time snapshot than it was trained or chosen on.
        </p>
      </header>
      {error && <Notice tone="error">{error}</Notice>}
      <ConnectNotice>Load some orders and the models will train on them.</ConnectNotice>

      {data?.forecasting && (
        <Panel title="Demand forecasting" aside={data.forecasting.split && <span className="text-[14px] text-smoke">Test from {data.forecasting.split.test_start}</span>}>
          <div className="space-y-7">
            {Object.entries(data.forecasting.levels).map(([level, e]) => (
              <div key={level}>
                <h3 className="mb-3 text-[17px] font-semibold capitalize">
                  {level} level ({num(e.series)} series): {e.champion.replaceAll("_", " ")} {e.promoted ? <Tag tone="good">challenger promoted</Tag> : <Tag>baseline kept</Tag>}
                </h3>
                <Ledger label={`Forecast candidates, ${level}`} rows={Object.entries(e.candidates)} rowKey={([n]) => n} columns={[
                  { key: "n", label: "Model", render: ([n]) => <span className={n === e.champion ? "font-semibold" : ""}>{n.replaceAll("_", " ")}</span> },
                  { key: "w", label: "WAPE", numeric: true, render: ([, c]) => dec(c.wape) },
                  { key: "m", label: "MAE", numeric: true, render: ([, c]) => dec(c.mae, 2) },
                  { key: "r", label: "RMSE", numeric: true, render: ([, c]) => dec(c.rmse, 2) },
                  { key: "s", label: "MASE", numeric: true, render: ([, c]) => dec(c.mase) },
                  { key: "b", label: "Bias", numeric: true, render: ([, c]) => (c.bias == null ? "—" : `${c.bias > 0 ? "+" : ""}${(c.bias * 100).toFixed(1)}%`) },
                  { key: "c", label: "80% coverage", numeric: true, render: ([, c]) => pct(c.coverage) },
                ]} />
                <p className="mt-2 text-[14px] text-smoke">Gate: {e.gate_reasons.join(" ")}{e.calibrated ? "" : " No interval shown: coverage outside 70–90%."}</p>
              </div>
            ))}
          </div>
        </Panel>
      )}

      {data?.churn && (
        <Panel title="Churn prediction">
          <p className="mb-4 text-[15px]">{data.churn.report.validation}</p>
          <Ledger label="Churn models" rows={data.churn.report.models} rowKey={(r) => r.model} columns={[
            { key: "m", label: "Model", render: (r) => <span className="font-semibold">{r.model.replaceAll("_", " ")} {r.model === data.churn!.report.champion && <Tag tone="good">in use</Tag>}</span> },
            { key: "a", label: "ROC-AUC", numeric: true, render: (r) => dec(r.test.roc_auc) },
            { key: "p", label: "PR-AUC", numeric: true, render: (r) => dec(r.test.pr_auc) },
            { key: "f", label: "F1", numeric: true, render: (r) => dec(r.test.f1) },
            { key: "b", label: "Brier", numeric: true, render: (r) => dec(r.test.brier) },
            { key: "t", label: "Fit (s)", numeric: true, render: (r) => dec(r.fit_seconds, 2) },
          ]} />
        </Panel>
      )}

      <div className="grid gap-6 xl:grid-cols-2">
        {data?.segmentation && (
          <Panel title="Customer segmentation">
            <p className="text-[15px] leading-relaxed">
              {num(data.segmentation.report.customers)} customers. K-Means (k={data.segmentation.report.kmeans.chosen_k}) silhouette{" "}
              {dec(data.segmentation.report.comparison.kmeans_silhouette)}; rule segments {dec(data.segmentation.report.comparison.rules_silhouette)};
              agreement (adjusted Rand) {dec(data.segmentation.report.comparison.adjusted_rand_index)}.
            </p>
          </Panel>
        )}
        {data?.market_basket && (
          <Panel title="Market basket">
            <p className="text-[15px] leading-relaxed">
              {num(data.market_basket.report.transactions)} orders, {num(data.market_basket.report.candidate_pairs)} product pairs
              tested, {num(data.market_basket.report.significant_pairs)} bought together more than chance would explain (p &lt; 0.001).
            </p>
          </Panel>
        )}
      </div>

      {data?.anomaly_detection && (
        <Panel title="Anomaly detection">
          <Ledger label="Detectors" rows={Object.entries(data.anomaly_detection)} rowKey={([n]) => n} columns={[
            { key: "d", label: "Detector", render: ([n]) => <span className="font-semibold">{n.replaceAll("_", " ")}</span> },
            { key: "v", label: "Version", render: ([, r]) => r.run.version },
            { key: "n", label: "New alerts", numeric: true, render: ([, r]) => num(r.metrics.new_alerts as number) },
            { key: "b", label: "Historical", numeric: true, render: ([, r]) => num(r.metrics.backfill_alerts as number) },
            { key: "c", label: "Data to", render: ([, r]) => r.run.cutoff_date },
          ]} />
        </Panel>
      )}

      {data && data.history.length > 0 && (
        <Panel title="Run history">
          <Ledger label="Model runs" rows={data.history} rowKey={(r) => r.id} columns={[
            { key: "t", label: "Task", render: (r) => r.task.replaceAll("_", " ") },
            { key: "a", label: "Algorithm", render: (r) => r.algorithm.replaceAll("_", " ") },
            { key: "v", label: "Version", render: (r) => r.version },
            { key: "w", label: "Ran", render: (r) => new Date(r.created_at).toLocaleString() },
            { key: "s", label: "", render: (r) => (r.stale ? <Tag>older data</Tag> : <Tag tone="good">current</Tag>) },
          ]} />
          <p className="mt-3 text-[14px] text-smoke">Offline benchmarks: {data.offline_benchmarks}</p>
        </Panel>
      )}
    </>
  );
}
