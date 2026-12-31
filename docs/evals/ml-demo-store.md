# Models on the demo store

Synthetic store `demo-store-1.0.0` (seed 20261231): 2025-06-28 to 2026-12-27, 50,121 orders, 114,543 lines, 5,229 refunds, 500 products. Built through the real importer; every model runs as the refresh job runs it. Thresholds were fixed before the first run and are not tuned to these labels. Synthetic data shows how the models behave on known patterns, not their accuracy on a real merchant. Regenerate: `cd apps/api && python -m evals.ml_eval`.

## Forecasting (locked latest 20% of dates, weekly origins, up to 30 days ahead)

### Store level (1 series): champion `ets_weekly`

| Model | WAPE | MAE | RMSE | MASE | Bias | 80% coverage |
|---|---|---|---|---|---|---|
| last_value | 0.222 | 82.30 | 103.96 | 1.465 | -0.118 | 59.2% |
| seasonal_naive | 0.207 | 76.72 | 100.80 | 1.366 | -0.019 | 63.0% |
| mean_7 | 0.203 | 75.16 | 98.69 | 1.338 | -0.014 | 59.2% |
| seasonal_mean_4 | 0.192 | 71.11 | 91.65 | 1.266 | -0.021 | 83.9% |
| ets_weekly (champion) | 0.187 | 69.35 | 90.43 | 1.235 | -0.023 | 63.0% |
| xgboost_pooled | 0.179 | 66.42 | 89.80 | 1.183 | -0.006 | 68.2% |

Gate: WAPE gain 4.2% < required 10%.

### Category level (10 series): champion `xgboost_pooled`

| Model | WAPE | MAE | RMSE | MASE | Bias | 80% coverage |
|---|---|---|---|---|---|---|
| last_value | 0.344 | 12.78 | 18.01 | 1.174 | -0.118 | 77.3% |
| seasonal_naive | 0.342 | 12.68 | 17.77 | 1.165 | -0.019 | 75.4% |
| mean_7 | 0.295 | 10.96 | 15.64 | 1.007 | -0.014 | 76.0% |
| seasonal_mean_4 | 0.285 | 10.60 | 14.84 | 0.973 | -0.021 | 81.2% |
| ets_weekly | 0.283 | 10.52 | 14.84 | 0.967 | -0.023 | 76.4% |
| xgboost_pooled (champion) | 0.249 | 9.26 | 12.94 | 0.851 | +0.016 | 81.4% |

Gate: Passed: WAPE and bias gates met.

### Sku level (289 series): champion `ets_weekly`

| Model | WAPE | MAE | RMSE | MASE | Bias | 80% coverage |
|---|---|---|---|---|---|---|
| last_value | 0.977 | 1.17 | 2.30 | 1.085 | -0.119 | 78.6% |
| seasonal_naive | 0.991 | 1.18 | 2.30 | 1.100 | -0.017 | 79.2% |
| mean_7 | 0.854 | 1.02 | 1.85 | 0.948 | -0.013 | 78.8% |
| seasonal_mean_4 | 0.861 | 1.03 | 1.86 | 0.956 | -0.019 | 80.2% |
| ets_weekly (champion) | 0.851 | 1.02 | 1.82 | 0.945 | -0.018 | 79.3% |
| xgboost_pooled | 0.943 | 1.13 | 1.71 | 1.048 | +0.238 | 83.2% |

Gate: WAPE gain -10.8% < required 10%. |bias| 23.8% > 10%.

## Anomaly detection against planted events

| Planted event | Date | Scope | Detected | By |
|---|---|---|---|---|
| drop (Checkout outage: most of the day's orders never happened.) | 2026-05-26 | store all | yes | baseline |
| spike (A social post went viral.) | 2026-08-01 | store all | yes | baseline, rate_monitor |
| drop (Payment provider degraded for most of the day.) | 2026-12-17 | store all | yes | baseline |
| cancellation_spike (A courier strike: many orders cancelled.) | 2026-11-22 | store all | yes | rate_monitor |
| stockout (Supplier delay: out of stock, so no sales.) | 2026-05-27 +11d | sku KL-06094 | no | — |
| refund_spike (A defective batch: most units of it were returned.) | 2026-11-03 +20d | sku KL-09074 | no | — |

Recall on planted events: **67%**. Alerts over the whole history: 145, of which 8 match a planted event. Of the 137 others, 35 fall on festival or promotion days (real demand shifts the generator put in, but did not label as anomalies) and 102 on ordinary days.

| Unlabeled alerts by source | Ordinary days | Festival / promotion days |
|---|---|---|
| baseline · net_sales_minor · category | 52 | 11 |
| baseline · net_sales_minor · store | 1 | 1 |
| baseline · units · category | 46 | 13 |
| rate_monitor · cancellation_rate · store | 0 | 3 |
| rate_monitor · order_count · store | 0 | 7 |
| rate_monitor · refund_rate · sku | 3 | 0 |

- stockout on sku KL-06094: Not monitored: the detectors watch store and category totals and store-wide rates; a single product's sales stopping is visible in the inventory and product screens, not as an alert.
- A planted refund spike counts as detected only if the product's refund-rate monitor fires in the event window; it needs at least 5 refunded lines in a 7-day window.

## Customer segmentation

| Segment | Customers | Median recency (days) | Median orders | Share of revenue |
|---|---|---|---|---|
| New customers | 621 | 13 | 1 | 1.5% |
| Inactive | 4,214 | 330 | 1 | 27.2% |
| At risk | 847 | 110 | 5 | 14.4% |
| High value | 630 | 15 | 21 | 36.8% |
| Loyal | 824 | 20 | 6 | 11.2% |
| Occasional | 2,677 | 72 | 1 | 8.9% |

K-Means (k=4 by silhouette) on standardized log RFM: silhouette 0.4013, Davies-Bouldin 0.7929. Rule segments on the same features: silhouette 0.1692, Davies-Bouldin 1.3327; agreement (adjusted Rand) 0.3873. Rule segments are what a merchant can act on and explain; K-Means is reported to show how well they separate customers in RFM space.

## Churn prediction

No eligible order in the 90 days after the snapshot, among customers who ordered within 365 days before it.

Time-based snapshots with no look-ahead: train T-270/-300/-330, model selection T-180, test T-90 (days before the last data day). Metrics are on the test snapshot.

Rows: {'train': 12397, 'selection': 6172, 'test': 7200}; churn rate on the test snapshot 72.2%.

| Model | Selection PR-AUC | Test ROC-AUC | Test PR-AUC | Precision | Recall | F1 | Brier | Fit (s) |
|---|---|---|---|---|---|---|---|---|
| recency_baseline | 0.847 | 0.724 | 0.861 | 0.750 | 0.947 | 0.837 | 0.207 | 0.0 |
| logistic_regression (champion) | 0.950 | 0.891 | 0.952 | 0.839 | 0.956 | 0.894 | 0.119 | 0.004 |
| random_forest | 0.949 | 0.893 | 0.953 | 0.847 | 0.950 | 0.895 | 0.117 | 0.214 |
| xgboost | 0.949 | 0.892 | 0.952 | 0.834 | 0.961 | 0.893 | 0.115 | 0.101 |

Best PR-AUC on the selection snapshot (never the test snapshot). Precision, recall and F1 use the threshold that maximized F1 on the selection snapshot. The churn rate is high because most customers of a store buy once; PR-AUC should be read against that base rate.

## Market basket

48,108 orders (31,803 with 2+ products), 27,185 candidate pairs, 30 significant (lift > 1, p < 0.001, ≥ 8 joint orders). Planted bundles recovered in the top 30: **30/30** (precision@30 1.00).

## Inventory

out of stock: 0 · reorder now: 28 · watch: 1 · overstock: 7 · not selling: 34 · healthy: 430

Runtime: 26.0 s (store build 8.4 s).
