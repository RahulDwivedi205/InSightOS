# Demand forecast benchmark

Synthetic portfolio: 20 stores × 365 days (`synthetic-1.0.0`, seed 7101, sha256 `e00cb08a8ff7c0b3…`), pipeline `fc-2.0.0`. Each store's latest 20% of dates is a locked test; models are retrained at every weekly origin on data before it and forecast up to 30 days ahead recursively. Errors are pooled across the whole eligible portfolio per level. Synthetic data shows the pipeline works and is leak-free; it is not evidence of accuracy on a real merchant.

## Sku level (356 series)

| Model | WAPE | Bias | MAE (units/day) | 80% interval coverage |
|---|---|---|---|---|
| last_value | 0.360 | -0.023 | 2.80 | 79.2% |
| seasonal_naive | 0.349 | -0.009 | 2.71 | 79.2% |
| mean_7 (strongest baseline) | 0.290 | -0.022 | 2.25 | 79.4% |
| xgboost_pooled (challenger) | 0.282 | +0.041 | 2.19 | 77.9% |

Relative WAPE gain vs strongest baseline: **2.8%** → gate **failed** (needs ≥ 10% and |bias| ≤ 10%). Challenger coverage within 70–90%. Per store: challenger promoted in 1/20, band calibrated in 20/20.

## Category level (81 series)

| Model | WAPE | Bias | MAE (units/day) | 80% interval coverage |
|---|---|---|---|---|
| last_value | 0.221 | -0.023 | 7.53 | 74.4% |
| seasonal_naive | 0.198 | -0.009 | 6.76 | 76.2% |
| mean_7 (strongest baseline) | 0.183 | -0.022 | 6.25 | 76.4% |
| xgboost_pooled (challenger) | 0.163 | +0.017 | 5.56 | 73.2% |

Relative WAPE gain vs strongest baseline: **11.2%** → gate **passed** (needs ≥ 10% and |bias| ≤ 10%). Challenger coverage within 70–90%. Per store: challenger promoted in 8/20, band calibrated in 18/20.

## Store level (20 series)

| Model | WAPE | Bias | MAE (units/day) | 80% interval coverage |
|---|---|---|---|---|
| last_value | 0.141 | -0.023 | 19.50 | 69.7% |
| seasonal_naive (strongest baseline) | 0.105 | -0.009 | 14.49 | 70.3% |
| mean_7 | 0.126 | -0.022 | 17.46 | 73.1% |
| xgboost_pooled (challenger) | 0.091 | -0.011 | 12.61 | 67.7% |

Relative WAPE gain vs strongest baseline: **13.0%** → gate **passed** (needs ≥ 10% and |bias| ≤ 10%). Challenger coverage outside 70–90%. Per store: challenger promoted in 13/20, band calibrated in 12/20.

Runtime: 41.5 s total, ≤ 3.82 s per store, peak RSS 68.2 MB. Regenerate with `PYTHONPATH=apps/api:. python -m ml.forecast_benchmark`.
