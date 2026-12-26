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

- `orders.csv`: `external_order_id*`, `ordered_at*`, `status*`, `currency*`, `external_customer_id`
- `order_items.csv`: `external_order_id*`, `external_line_id*`, `sku*`, `quantity*`, `unit_price*`, `line_discount`
- `products.csv`: `sku*`, `name*`, `category`
- `refunds.csv` *(optional)*: `external_refund_id*`, `external_line_id*`, `external_order_id*`, `refunded_at*`, `amount*`, `returned_quantity`
