# InsightOS ML benchmarks

Offline evaluation for the forecasting and anomaly models (PRD §7). The production code lives in
`apps/api/app/ml/`. This folder holds the seeded synthetic data generator, the two benchmark
scripts, and their frozen reports.

```bash
# from the repo root, with the API's virtualenv (scikit-learn comes from the `dev`/`bench` extra)
PYTHONPATH=apps/api:. python -m ml.forecast_benchmark   # ~45 s  -> reports/forecast_benchmark.{json,md}
PYTHONPATH=apps/api:. python -m ml.anomaly_benchmark    # ~2 min -> reports/anomaly_benchmark.{json,md}
```

`manifest.json` records the generator version, seeds, dataset SHA-256 fingerprints, library
versions and report checksums. Re-running with the same versions reproduces the reports exactly,
apart from runtimes.

## Forecasting (`fc-2.1.0`)

- **Candidates:** five baselines and one challenger.
  - Baselines: repeat yesterday, repeat last week, the 7-day mean, the same weekday's 4-week mean
    (`seasonal_mean_4`), and exponential smoothing with a weekly additive season
    (`ets_weekly`, ETS(A,N,A) with fixed alpha 0.2 and gamma 0.1, so nothing is tuned on the test).
  - Challenger: one pooled XGBoost model, trained once per store across all eligible store,
    category and SKU series, on point-in-time features: lags 1/7/14/28, rolling 7/28-day mean
    and standard deviation, share of non-zero days, level, weekday, month and scope level.
    Targets are scaled by each series' 28-day level.
- **Metrics:** WAPE (the gate metric), MAE, RMSE, MASE (MAE over the in-sample weekly-naive MAE,
  from training data only), signed bias and 80% interval coverage.
- **Protocol:**
  - The latest 20% of dates (at least 28) form a locked test set.
  - Interval calibration uses only the 28 validation days before the test.
  - At every weekly origin the model is retrained on data before that origin, then forecasts
    30 days recursively: future lags use its own predictions, never actuals.
- **Gate (per scope level):** the challenger is promoted only if it beats the *strongest*
  baseline's WAPE by at least 10% and its |bias| is at most 10%. Otherwise the strongest baseline
  is used.
- **80% band:** built from validation residual quantiles per horizon bucket. It is shown only if
  test coverage lands in 70–90%.
- **Sparse series:**
  - A SKU with too little history uses its category's champion forecast scaled by the SKU's
    28-day share, with no band.
  - A scope with fewer than 14 days of data gets no forecast.
- **Artifacts:** XGBoost's own UBJSON format plus a SHA-256 checksum (never pickle). They load
  only if the checksum matches.

**Result (seed 7101, 20 stores, same frozen data as `fc-2.0.0`):** the new `ets_weekly` baseline
is the strongest model at every level. Pooled WAPE:

| Level | fc-2.0.0 champion | ets_weekly | XGBoost vs ets_weekly |
|---|---|---|---|
| Store | 0.091 (XGBoost) | **0.082** | 11.4% worse |
| Category | 0.163 (XGBoost) | **0.155** | 5.0% worse |
| SKU | 0.290 (7-day mean) | **0.272** | 3.6% worse |

So the gate keeps the baseline everywhere on this portfolio. Deployed forecasts are about 10%
(store), 5% (category) and 6% (SKU) lower in WAPE than under `fc-2.0.0`, because a stronger
baseline is now available, not because the challenger improved. The gate still runs per store, so
on a store where XGBoost wins by 10% or more (the demo store's categories, for example) it is
used. Store-level ETS band coverage is 68%, just under the 70% acceptance bar; stores where that
happens show no band.

## Anomaly detection (`an-2.0.0`)

- **Deployed: robust same-weekday baseline.** For each store and category, net sales and units
  are compared with the median of the same weekday over the previous 84 days.
  - The comparison is in log space, so ×2 and ×0.5 are equally far from normal.
  - The median is adjusted for the recent level, so trend and seasonality are not flagged.
  - An alert needs a robust z of at least 5 and a material move: at least 20% and above an
    absolute floor.
  - Scopes averaging fewer than 5 orders a day are never alerted: one missing order would read
    as a -100% "drop".
- **Challenger: Isolation Forest,** fitted walk-forward on past days only. It was not deployed:
  on both the tuning and the report data it adds false alerts faster than it adds detections
  (PRD 7.2: retain the baseline if the challenger fails). It is kept in the benchmark so the
  comparison stays visible.
- **Backfill:** events older than the latest complete date minus 7 days are labeled historical.
  They are not raised as new alerts.

**Result (seed 7202, 20 stores, 103 injected events):** precision 0.77, recall 0.82, **F1 0.79**,
and 0.16 false alerts per store per week. The false-alert target (≤ 2) is met. F1 is just under
the 0.8 target.

**How the settings were chosen.** Thresholds, lookback and rules were swept on a separate tuning
seed (1001, 10 stores), where the deployed settings reach F1 0.86. The report seed was not used to
pick any parameter value. It was, however, run after each tuning round, and the weak drop recall
it showed is what prompted trying log-space scoring. Treat 0.79 as a lightly-seen holdout figure,
not a pristine one. A fresh seed is the honest next check.

## Limits

These are synthetic data. They show the pipeline is leak-free, reproducible and behaves sensibly.
They are not evidence of accuracy on a real merchant's data, which needs real backtests and
merchant feedback on alerts.
