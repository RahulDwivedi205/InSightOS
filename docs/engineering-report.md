# Engineering report: flagship upgrade (2026-12-31)

What changed in InsightOS during the flagship upgrade, how each part was tested, and what is
still open. Every number below comes from a run recorded in this repository (`docs/evals`,
`ml/reports`) or from the test suites. Nothing is projected.

## Checklist

| Feature | Previous status | Changes made | Test result | Current status |
|---|---|---|---|---|
| Audit and bug fixes | Homepage sample alerts did not open; first import into a fresh Postgres stalled for over 11 minutes under RLS | Sample alerts open their details; metric rebuild rewritten without the streaming join (orders, products and refunds read into dictionaries, then order lines streamed alone) | Full 50k-order demo import in 86 s locally (was over 11 min and still running), 195 s on Neon | Done |
| One-click live demo | Onboarding could load a demo into your own account after sign-up | `POST /auth/guest` creates a 2-hour, read-only viewer in a seeded synthetic workspace; banner on every screen; Start again / Exit; capacity cap and per-IP limit; daily cleanup | 8 guest tests (read access, every write refused, isolation from other tenants, expiry, cap); verified locally as a guest over HTTP | Live on Neon (seeded 2026-12-31) |
| Business analytics | Net sales, orders, AOV, units, top products | Costs, stock, lead times, regions imported; Overview / Revenue / Customers / Products / Orders with filters, comparisons, sorting, paging and CSV export | Business-analytics tests against an independent calculation; endpoints 8–55 ms warm locally | Done |
| Demand forecasting | Seasonal baselines vs XGBoost, XGBoost rarely promoted | ETS (weekly seasonality) and 4-week seasonal mean added as baselines; RMSE and MASE reported | Frozen benchmark: ETS beats the old champion at every level (store WAPE 0.0911 to 0.082); demo store: ETS at store and SKU level, XGBoost at category level (passed the gate) | Done (`fc-2.1.0`) |
| Anomaly detection | Same-weekday robust baseline on sales and units | Rate monitors for cancellations, refunds and order volume, with contributors by region, category and product, plus steps to check | 4 of 6 planted demo events found; the refund spike was missed and the stockout is not monitored (reported, thresholds not tuned) | Done, with known misses |
| Customer segmentation | None | RFM rule segments and numpy K-Means (k chosen by silhouette) | K-Means silhouette 0.401 vs 0.169 for the rules; silhouette, Davies–Bouldin and ARI match scikit-learn in tests | Done |
| Churn prediction | None | Recency baseline, logistic regression, random forest and XGBoost on time snapshots; champion chosen on a later snapshot; risk factors per customer | Test snapshot: LR ROC-AUC 0.891, PR-AUC 0.952 vs baseline 0.724 | Done |
| Market basket | None | Apriori pairs with lift and a Poisson significance test | 30 of 30 planted pairs recovered | Done |
| Inventory | None | Days of cover, safety stock, reorder point, order quantity, statuses | Unit tests on formulas; demo: 28 reorder now, 7 overstock | Done |
| Insights engine | None | Rule-based ranked observations (sales drivers, rates, customers, inventory, basket, alerts) | Tested on the demo store; every figure comes from the analytics facts | Done |
| ML performance screen | Forecast metrics only on the forecasts page | Models screen: every recorded evaluation, gate reasons, run history | Response fields checked against the live API | Done |
| AI analyst | 8 tools; profit and restock always declined | 6 new tools (business metrics and profit, categories, customer segments, inventory, basket pairs, insights) in both the rule engine and Claude | Main set 100% (unchanged); held-out v2 38.6% before and after; 6 new grounding tests | Done; held-out accuracy unchanged |
| Analyst evaluation | Held-out v1 69% (already read while fixing) | Held-out v2 (44 questions) frozen before any change, run before and after | No change from the new tools; misses documented, not tuned | Documented; Claude not evaluated (costs money, needs approval) |
| Reports | CSV exports | Printable sales report (Save as PDF) built from the same API calls as the screens | Built and type-checked; figures come from the same endpoints | Done (browser print, no server PDF) |
| UI | Existing design | Six new screens built only from existing components and styles (design kept as asked) | `next build` passes; TypeScript clean | Done |
| Tests | 197 API tests | Customer intelligence, demo/guest and analyst business tests | API: 214 passed and 6 skipped (SQLite); 220 passed (Postgres, least-privilege role, RLS enforced); web: 79 passed | Done |
| Docs and CI | Metric dictionary covered core metrics | Metric dictionary (business metrics, models), README, architecture, eval README, this report | CI already runs lint, both test suites, the migration round-trip and the web build | Done |
| Database | Neon at migration 0010 | Migration 0011 (costs, stock, regions, guest fields, `customer_scores`); applied to Neon before the push | `alembic check` clean; upgrade and downgrade tested on an isolated DB | Done |

## Still open

- **Claude analyst evaluation:** `--engine claude` has never been run. It needs an API key and spends money.
- **Held-out analyst accuracy:** 38.6%. Raising it honestly needs a model-based router or a new held-out set.
- **Anomaly detection gaps:** stockouts are not monitored, and the planted refund spike (4 refunds on 20 order lines) is below the detector's threshold.
- **Alert noise:** on the demo store, the baseline category detectors raise about 100 alerts on ordinary days. Thresholds were left as fixed before evaluation.
- **PDF output:** the report is browser print / Save as PDF, not a server-generated file.
- **Upstash Redis on Vercel:** still pending. Rate limits fall back to Postgres meanwhile.

## Resume bullets

- Built InsightOS, a multi-tenant e-commerce BI platform (Next.js, FastAPI, PostgreSQL with forced row-level security), with a one-click read-only live demo on a 50,000-order synthetic store; 220 API tests pass against Postgres as a least-privilege role.
- Added weekly ETS and seasonal baselines to the forecasting pipeline behind an XGBoost promotion gate, cutting store-level WAPE from 0.091 to 0.082 on a frozen benchmark, and wrote numpy K-Means, churn models (ROC-AUC 0.89 vs 0.72 baseline), Apriori basket mining and inventory reorder logic with no scikit-learn in production.
- Found and fixed a Postgres query stall in the metric rebuild (rows inserted in the same transaction had no planner statistics) by replacing a streaming join with dictionary lookups: the first 50,000-order import went from over 11 minutes to 86 seconds.
- Made the AI analyst answer only from 14 read-only, tenant-scoped tools with every number checked against tool output, and evaluated it on frozen held-out questions written before any changes, reporting accuracy as measured (100% main set, 38.6% held-out) rather than tuning it to the test.
