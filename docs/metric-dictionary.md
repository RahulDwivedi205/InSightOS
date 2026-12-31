# InsightOS Metric Dictionary & Data Contracts

All monetary amounts are stored as **integer minor currency units** (e.g., paise for INR, cents for USD) and computed using exact `Decimal` arithmetic before final rounding/formatting.

Timestamps are stored in **UTC** (`ISO-8601`). Reporting date boundaries (`start` inclusive, `end` exclusive) use the **store's local reporting timezone**.

---

## 1. Core Metrics (MVP / P0)

| Metric | Key | Definition |
| :--- | :--- | :--- |
| **Gross item sales** | `gross_sales_minor` | Sum of `unit_price_minor × quantity` on eligible order lines, excluding shipping and tax. |
| **Discounts** | `discount_minor` | Sum of explicit item `discount_minor` on eligible order lines (allocated by adapter when needed). |
| **Net item sales** | `net_sales_minor` | `gross_sales_minor - discount_minor - refunded_minor`. |
| **Orders** | `orders` | Count of distinct eligible `order_id`s purchased in the period, excluding canceled and pending orders. |
| **AOV** | `aov_minor` | `net_sales_minor / orders` (rounded half-up to nearest minor unit); `null` when `orders == 0`. |
| **Units sold** | `units` | Sum of positive purchased `quantity` on eligible order lines; returned units are tracked separately. |
| **Refund value** | `refunded_minor` | Recorded item refunds attributed to the **original sale date** (`ordered_at` in store timezone) in MVP, as of last refresh. |
| **Change %** | `change_pct` | `(current - previous) / previous × 100`; `null` when `previous == 0`. |

---

## 2. Recognition Convention

- **Eligible statuses**: Include orders whose mapped status is `paid`, `fulfilled`, or `completed`.
- **Excluded statuses**: Exclude `canceled` and `pending` orders from all sales, order count, and unit metrics.
- **Refund handling**:
  - For refunded orders, preserve the original eligible sale (`gross_sales_minor`, `discount_minor`, `orders`, `units`), then subtract explicit refund amounts (`refunded_minor`).
  - Never subtract both negative quantities and refund records twice.
  - Because sales date is purchase date, late refunds restate historical figures for the original sale date.
  - If refund tracking is unavailable for an import/store (`refunds_available = false`), display sales after discounts labeled **"refunds unavailable"** instead of net sales or net AOV.
- **Operational scope**: Metrics are operational decision-support indicators, not audited accounting revenue.
- **Zero vs. Missing**: Days within confirmed complete date coverage with no eligible orders are `0` (`coverage_status = 'complete'`). Days outside confirmed coverage are marked `missing` (`coverage_status = 'missing'`).

---

## 3. Canonical CSV Schemas

One store per upload. Required columns are marked with `*`.

- `orders.csv`: `external_order_id*`, `ordered_at*`, `status*`, `currency*`, `external_customer_id`, `region`
- `order_items.csv`: `external_order_id*`, `external_line_id*`, `sku*`, `quantity*`, `unit_price*`, `line_discount`
- `products.csv`: `sku*`, `name*`, `category`, `unit_cost`, `stock_on_hand`, `lead_time_days`
- `refunds.csv` *(optional)*: `external_refund_id*`, `external_line_id*`, `external_order_id*`, `refunded_at*`, `amount*`, `returned_quantity`
- Optional business columns (validated and stored when present; an older file without them never wipes stored values):
  `orders.csv` `region`; `products.csv` `unit_cost` (per unit, store currency), `stock_on_hand` (units now), `lead_time_days` (supplier lead time).

---

## 4. Business analytics (Analytics screen, report, analyst)

Computed by `apps/api/app/services/analytics/metrics.py` over the store's facts. A period is
`[start, end_exclusive)` by order date in the store timezone; refunds and returns count on the
original order's date. A ratio with a zero denominator is `null` (shown as "—"), never 0.
Comparison periods: the previous period of equal length, or the same dates a year earlier.

| Metric | Key | Definition |
| :--- | :--- | :--- |
| Units per order | `units_per_order` | `units / orders` |
| Discount rate | `discount_rate` | `discount_minor / gross_sales_minor` |
| Refund rate | `refund_rate` | `refunded_minor / gross_sales_minor` (value-based) |
| Return rate | `return_rate` | `returned_units / units` |
| Cancellation rate | `cancellation_rate` | canceled orders / all orders placed in the period (any status) |
| Customers | `customers` | distinct customer ids with an eligible order in the period (orders without an id are excluded) |
| New customers | `new_customers` | customers whose first eligible order ever falls in the period |
| Returning customers | `returning_customers` | `customers - new_customers` |
| Repeat purchase rate | `repeat_purchase_rate` | share of the period's customers with ≥ 2 eligible orders up to the period end |
| Retention rate | `retention_rate` | share of the comparison period's customers who ordered again in this period |
| Gross profit | `gross_profit_minor` | for lines whose product has a `unit_cost`: net sales − unit_cost × (units − returned units). `null` with no costs |
| Gross margin | `gross_margin` | `gross_profit_minor /` net sales of costed lines |
| Cost coverage | `cost_coverage` | net sales of costed lines / all net sales: how much of the store profit covers |
| Top-20% share | `top_20pct_share` | net-sales share of the best-selling 20% of selling products (Pareto concentration) |

Shipping, payment fees and overheads are never in the data, so gross profit is not net profit.

## 5. Model outputs

- **Customer segments** (`app/ml/customers.py`), as of the last data day, highest priority first:
  new (first order ≤ 30 days ago), inactive (no order for > 180 days), at risk (≥ 2 orders and
  silent for longer than max(60 days, twice their median gap between orders)), high value (top 10%
  by spend), loyal (≥ 4 orders, last one ≤ 60 days ago), occasional (the rest). K-Means on
  standardised log recency, frequency and spend is reported alongside for comparison
  (silhouette, Davies–Bouldin, adjusted Rand).
- **Churn**: a customer active in the past 365 days who places no eligible order in the next 90
  days. Trained on three older snapshots, model chosen on a later one (PR-AUC), measured on the
  latest snapshot whose 90-day outcome is fully known. Scores are probabilities.
- **Market basket**: product pairs in ≥ 8 orders whose co-occurrence beats independence with
  lift > 1 and a Poisson tail p < 0.001. `confidence_a_to_b` = orders with both / orders with A.
- **Inventory** (`app/ml/inventory.py`), demand = last 28 days of eligible units (days without
  sales count as 0): days of cover = stock / mean daily units; safety stock = 1.645 × sd ×
  √lead time (95% service level); reorder point = mean × lead time + safety stock; order
  quantity = reorder point + mean × 14 review days − stock. Statuses: out of stock, reorder now,
  watch, overstock (> 120 days of cover), not selling, healthy.
- **Insights** (`app/services/insights.py`): fixed rules comparing the last 28 days with the 28
  before (sales drivers, categories, cancellation and refund rates with a 21-day refund lag, new
  customers, churn risk, inventory, basket pairs, open alerts), each with a materiality threshold.
  They state what changed and where; they do not claim causes.
