# Demand forecast benchmark

Synthetic portfolio: 20 stores × 365 days (`synthetic-1.0.0`, seed 7101, sha256 `e00cb08a8ff7c0b3…`), pipeline `fc-2.1.0`. Each store's latest 20% of dates is a locked test; models are retrained at every weekly origin on data before it and forecast up to 30 days ahead recursively. Errors are pooled across the whole eligible portfolio per level. Synthetic data shows the pipeline works and is leak-free; it is not evidence of accuracy on a real merchant.

## Sku level (356 series)

| Model | WAPE | Bias | MAE (units/day) | RMSE | MASE | 80% interval coverage |
|---|---|---|---|---|---|---|
| last_value | 0.360 | -0.023 | 2.80 | 4.30 | 1.082 | 79.2% |
| seasonal_naive | 0.349 | -0.009 | 2.71 | 4.11 | 1.050 | 79.2% |
| mean_7 | 0.290 | -0.022 | 2.25 | 3.47 | 0.868 | 79.4% |
| seasonal_mean_4 | 0.282 | -0.013 | 2.19 | 3.30 | 0.850 | 79.0% |
| ets_weekly (strongest baseline) | 0.272 | -0.012 | 2.11 | 3.17 | 0.819 | 79.5% |
| xgboost_pooled (challenger) | 0.282 | +0.041 | 2.19 | 3.26 | 0.849 | 77.9% |

Relative WAPE gain vs strongest baseline: **-3.6%** → gate **failed** (needs ≥ 10% and |bias| ≤ 10%). Challenger coverage within 70–90%. Per store: challenger promoted in 0/20, band calibrated in 20/20.

## Category level (81 series)

| Model | WAPE | Bias | MAE (units/day) | RMSE | MASE | 80% interval coverage |
|---|---|---|---|---|---|---|
| last_value | 0.221 | -0.023 | 7.53 | 10.38 | 1.175 | 74.4% |
| seasonal_naive | 0.198 | -0.009 | 6.76 | 9.13 | 1.063 | 76.2% |
| mean_7 | 0.183 | -0.022 | 6.25 | 8.77 | 0.966 | 76.4% |
| seasonal_mean_4 | 0.161 | -0.013 | 5.51 | 7.49 | 0.867 | 75.0% |
| ets_weekly (strongest baseline) | 0.155 | -0.012 | 5.29 | 7.18 | 0.832 | 74.8% |
| xgboost_pooled (challenger) | 0.163 | +0.017 | 5.56 | 7.62 | 0.870 | 73.2% |

Relative WAPE gain vs strongest baseline: **-5.0%** → gate **failed** (needs ≥ 10% and |bias| ≤ 10%). Challenger coverage within 70–90%. Per store: challenger promoted in 0/20, band calibrated in 16/20.

## Store level (20 series)

| Model | WAPE | Bias | MAE (units/day) | RMSE | MASE | 80% interval coverage |
|---|---|---|---|---|---|---|
| last_value | 0.141 | -0.023 | 19.50 | 26.09 | 1.431 | 69.7% |
| seasonal_naive | 0.105 | -0.009 | 14.49 | 18.84 | 1.094 | 70.3% |
| mean_7 | 0.126 | -0.022 | 17.46 | 23.50 | 1.270 | 73.1% |
| seasonal_mean_4 | 0.084 | -0.013 | 11.58 | 15.12 | 0.877 | 68.7% |
| ets_weekly (strongest baseline) | 0.082 | -0.012 | 11.33 | 14.88 | 0.856 | 68.2% |
| xgboost_pooled (challenger) | 0.091 | -0.011 | 12.61 | 16.82 | 0.944 | 67.7% |

Relative WAPE gain vs strongest baseline: **-11.4%** → gate **failed** (needs ≥ 10% and |bias| ≤ 10%). Challenger coverage outside 70–90%. Per store: challenger promoted in 0/20, band calibrated in 13/20.

Runtime: 34.5 s total, ≤ 1.94 s per store, peak RSS 81.3 MB. Regenerate with `PYTHONPATH=apps/api:. python -m ml.forecast_benchmark`.
