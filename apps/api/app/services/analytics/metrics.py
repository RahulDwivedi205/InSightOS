"""Business metrics over StoreFacts. Formulas: docs/metric-dictionary.md ("Business analytics").

Conventions:
  - A period is [start, end_exclusive) in store-local dates, by the order's date. Refunds and
    returns count against the original order's date (as on the dashboard).
  - Sales figures use eligible orders only (paid, fulfilled, completed).
  - With a category filter, line figures use that category's lines and an order counts once if
    it has any line in the category. A region filter keeps orders shipped to that region.
  - A ratio with a zero denominator is None ("—"), never 0.
  - Profit and margins use only lines whose product has a unit cost; `cost_coverage` says what
    share of net sales that is. With no costs at all they are None.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import numpy as np

from app.services.analytics.facts import STATUSES, StoreFacts

GRANULARITIES = ("day", "week", "month")
COMPARISONS = ("previous", "yoy", "none")


@dataclass(frozen=True)
class Scope:
    start: date
    end_exclusive: date
    category: str | None = None
    region: str | None = None

    @property
    def days(self) -> int:
        return (self.end_exclusive - self.start).days

    def shifted(self, compare: str) -> Scope | None:
        if compare == "previous":
            return Scope(self.start - timedelta(days=self.days), self.start, self.category, self.region)
        if compare == "yoy":
            return Scope(_year_back(self.start), _year_back(self.end_exclusive), self.category, self.region)
        return None

    def describe(self) -> dict[str, Any]:
        return {"start": self.start.isoformat(), "end_exclusive": self.end_exclusive.isoformat(),
                "category": self.category, "region": self.region}


def _year_back(d: date) -> date:
    try:
        return d.replace(year=d.year - 1)
    except ValueError:  # 29 February
        return d.replace(year=d.year - 1, day=28)


def ratio(num: float | None, den: float | None, places: int = 4) -> float | None:
    if num is None or den is None or den == 0:
        return None
    return round(float(num) / float(den), places)


def half_up(num: int, den: int) -> int | None:
    if den <= 0:
        return None
    return int((Decimal(num) / Decimal(den)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def change(cur: float | None, prev: float | None) -> dict[str, Any]:
    """Absolute and relative change; relative is None when the previous value is 0 or missing."""
    if cur is None or prev is None:
        return {"previous": prev, "delta": None, "pct": None}
    return {"previous": prev, "delta": cur - prev,
            "pct": None if prev == 0 else round((cur - prev) / abs(prev) * 100, 2)}


# ------------------------------------------------------------------ masks ---------------------

def _category_index(f: StoreFacts, category: str | None) -> int | None:
    if not category:
        return None
    try:
        return f.categories.index(category)
    except ValueError:
        return -1  # unknown category: matches nothing


def _region_index(f: StoreFacts, region: str | None) -> int | None:
    if not region:
        return None
    try:
        return f.regions.index(region)
    except ValueError:
        return -1


def line_mask(f: StoreFacts, s: Scope, eligible: bool = True) -> np.ndarray:
    day = f.o_day[f.l_order]
    m = (day >= s.start.toordinal()) & (day < s.end_exclusive.toordinal())
    if eligible:
        m &= f.o_eligible[f.l_order]
    ci = _category_index(f, s.category)
    if ci is not None:
        m &= f.p_category[f.l_product] == ci
    ri = _region_index(f, s.region)
    if ri is not None:
        m &= f.o_region[f.l_order] == ri
    return m


def order_mask(f: StoreFacts, s: Scope, eligible: bool = True) -> np.ndarray:
    """Orders in the scope. With a category, orders having at least one line in it."""
    m = (f.o_day >= s.start.toordinal()) & (f.o_day < s.end_exclusive.toordinal())
    if eligible:
        m &= f.o_eligible
    ri = _region_index(f, s.region)
    if ri is not None:
        m &= f.o_region == ri
    ci = _category_index(f, s.category)
    if ci is not None:
        has = np.zeros(f.o_day.size, dtype=bool)
        has[f.l_order[f.p_category[f.l_product] == ci]] = True
        m &= has
    return m


# ------------------------------------------------------------------ totals --------------------

def _costs(f: StoreFacts, lm: np.ndarray) -> tuple[int, int, int]:
    """(cost of goods kept, net sales of costed lines, net sales of all lines) for masked lines."""
    unit_cost = f.p_unit_cost[f.l_product[lm]]
    costed = np.isfinite(unit_cost)
    kept = (f.l_qty[lm] - f.l_returned[lm])[costed]
    cost = int(np.round(np.sum(unit_cost[costed] * kept)))
    net_lines = f.l_gross[lm] - f.l_discount[lm] - f.l_refund[lm]
    return cost, int(net_lines[costed].sum()), int(net_lines.sum())


def _first_order_day(f: StoreFacts) -> np.ndarray:
    first = np.full(len(f.customers), np.iinfo(np.int64).max, dtype=np.int64)
    m = f.o_eligible & (f.o_customer >= 0)
    np.minimum.at(first, f.o_customer[m], f.o_day[m])
    return first


def totals(f: StoreFacts, s: Scope) -> dict[str, Any]:
    lm = line_mask(f, s)
    om = order_mask(f, s)
    gross = int(f.l_gross[lm].sum())
    discount = int(f.l_discount[lm].sum())
    refunded = int(f.l_refund[lm].sum())
    net = gross - discount - refunded
    units = int(f.l_qty[lm].sum())
    returned = int(f.l_returned[lm].sum())
    orders = int(np.unique(f.l_order[lm]).size)
    lines = int(lm.sum())
    refunded_orders = int(np.unique(f.l_order[lm & (f.l_refund > 0)]).size)
    discounted_orders = int(np.unique(f.l_order[lm & (f.l_discount > 0)]).size)

    placed = order_mask(f, s, eligible=False)
    canceled = int((placed & (f.o_status == STATUSES.index("canceled"))).sum())
    placed_n = int(placed.sum())

    cost, costed_net, _ = _costs(f, lm)
    has_cost = f.has_costs and costed_net != 0
    profit = costed_net - cost if has_cost else None

    out: dict[str, Any] = {
        "gross_sales_minor": gross,
        "discount_minor": discount,
        "refunded_minor": refunded,
        "net_sales_minor": net,
        "orders": orders,
        "units": units,
        "aov_minor": half_up(net, orders),
        "units_per_order": ratio(units, orders, 3),
        "lines_per_order": ratio(lines, orders, 3),
        "discount_rate": ratio(discount, gross),
        "discounted_order_rate": ratio(discounted_orders, orders),
        "refund_rate": ratio(refunded, gross),
        "refunded_order_rate": ratio(refunded_orders, orders),
        "return_rate": ratio(returned, units),
        "returned_units": returned,
        "orders_placed": placed_n,
        "canceled_orders": canceled,
        "cancellation_rate": ratio(canceled, placed_n),
        "gross_profit_minor": profit,
        "gross_margin": ratio(profit, costed_net) if has_cost else None,
        "cost_coverage": ratio(costed_net, net) if f.has_costs else None,
    }
    if f.has_customers:
        cust = f.o_customer[om]
        identified = cust[cust >= 0]
        active = np.unique(identified)
        first = _first_order_day(f)
        new = int(np.sum(first[active] >= s.start.toordinal())) if active.size else 0
        # Orders per customer over all history up to the period end.
        upto = f.o_eligible & (f.o_customer >= 0) & (f.o_day < s.end_exclusive.toordinal())
        lifetime_orders = np.bincount(f.o_customer[upto], minlength=len(f.customers))
        out.update({
            "customers": int(active.size),
            "new_customers": new,
            "returning_customers": int(active.size) - new,
            "repeat_purchase_rate": ratio(int(np.sum(lifetime_orders[active] >= 2)), int(active.size)),
            "identified_order_share": ratio(int(identified.size), int(om.sum())),
        })
    else:
        out.update({"customers": None, "new_customers": None, "returning_customers": None,
                    "repeat_purchase_rate": None, "identified_order_share": None})
    return out


def retention(f: StoreFacts, cur: Scope, prev: Scope | None) -> float | None:
    """Share of the previous period's customers who bought again in the current period."""
    if prev is None or not f.has_customers:
        return None
    a = set(np.unique(f.o_customer[order_mask(f, cur)]).tolist()) - {-1}
    b = set(np.unique(f.o_customer[order_mask(f, prev)]).tolist()) - {-1}
    return ratio(len(a & b), len(b))


# ------------------------------------------------------------------ series --------------------

def _bucket_starts(days: np.ndarray, granularity: str) -> np.ndarray:
    if granularity == "day":
        return days
    if granularity == "week":  # weeks start on Monday
        return days - (days + 6) % 7  # ordinal 1 (0001-01-01) is a Monday
    out = np.empty_like(days)
    cache: dict[int, int] = {}
    for i, d in enumerate(days):
        v = cache.get(int(d))
        if v is None:
            dt = date.fromordinal(int(d))
            v = cache[int(d)] = date(dt.year, dt.month, 1).toordinal()
        out[i] = v
    return out


def series(f: StoreFacts, s: Scope, granularity: str = "day") -> list[dict[str, Any]]:
    lm = line_mask(f, s)
    om = order_mask(f, s)
    day = f.o_day[f.l_order[lm]]
    keys = _bucket_starts(day, granularity)
    # Every bucket in the period appears, empty ones as zero (the store had no sales then).
    all_days = np.arange(s.start.toordinal(), s.end_exclusive.toordinal())
    buckets = np.unique(_bucket_starts(all_days, granularity)) if all_days.size else np.array([], dtype=np.int64)
    idx = np.searchsorted(buckets, keys)
    n = buckets.size

    def by(values: np.ndarray) -> np.ndarray:
        return np.bincount(idx, weights=values, minlength=n) if n else np.zeros(0)

    gross = by(f.l_gross[lm])
    discount = by(f.l_discount[lm])
    refund = by(f.l_refund[lm])
    units = by(f.l_qty[lm])
    o_keys = _bucket_starts(f.o_day[om], granularity)
    orders = np.bincount(np.searchsorted(buckets, o_keys), minlength=n) if n else np.zeros(0)
    new_by = np.zeros(n)
    if f.has_customers and n:
        first = _first_order_day(f)
        firsts = first[(first >= s.start.toordinal()) & (first < s.end_exclusive.toordinal())]
        new_by = np.bincount(np.searchsorted(buckets, _bucket_starts(firsts, granularity)), minlength=n)
    unit_cost = f.p_unit_cost[f.l_product[lm]]
    costed = np.isfinite(unit_cost)
    cost = by(np.where(costed, np.nan_to_num(unit_cost) * (f.l_qty[lm] - f.l_returned[lm]), 0.0))
    costed_net = by(np.where(costed, f.l_gross[lm] - f.l_discount[lm] - f.l_refund[lm], 0))

    out = []
    for i, b in enumerate(buckets):
        net = int(gross[i] - discount[i] - refund[i])
        o = int(orders[i])
        point = {
            "period_start": date.fromordinal(int(b)).isoformat(),
            "gross_sales_minor": int(gross[i]),
            "discount_minor": int(discount[i]),
            "refunded_minor": int(refund[i]),
            "net_sales_minor": net,
            "orders": o,
            "units": int(units[i]),
            "aov_minor": half_up(net, o),
            "new_customers": int(new_by[i]) if f.has_customers else None,
            "gross_profit_minor": round(costed_net[i] - cost[i]) if f.has_costs else None,
        }
        out.append(point)
    return out


# ------------------------------------------------------------------ breakdowns ----------------

def _per_product(f: StoreFacts, s: Scope) -> dict[str, np.ndarray]:
    lm = line_mask(f, s)
    n = len(f.skus)
    prod = f.l_product[lm]

    def by(v: np.ndarray) -> np.ndarray:
        return np.bincount(prod, weights=v, minlength=n)

    unit_cost = f.p_unit_cost[prod]
    costed = np.isfinite(unit_cost)
    order_prod = np.unique(np.stack([f.l_order[lm], prod]), axis=1) if lm.any() else np.zeros((2, 0), dtype=np.int64)
    return {
        "gross": by(f.l_gross[lm]),
        "net": by(f.l_gross[lm] - f.l_discount[lm] - f.l_refund[lm]),
        "refund": by(f.l_refund[lm]),
        "units": by(f.l_qty[lm]),
        "returned": by(f.l_returned[lm]),
        "orders": np.bincount(order_prod[1], minlength=n),
        "cost": by(np.where(costed, np.nan_to_num(unit_cost) * (f.l_qty[lm] - f.l_returned[lm]), 0.0)),
    }


PRODUCT_SORTS = ("net_sales", "units", "growth", "return_rate", "margin", "refunded")


def product_table(
    f: StoreFacts, s: Scope, prev: Scope | None, sort: str = "net_sales", descending: bool = True,
    limit: int = 25, offset: int = 0, search: str | None = None,
) -> dict[str, Any]:
    cur = _per_product(f, s)
    before = _per_product(f, prev) if prev else None
    total_net = float(cur["net"].sum())
    rows = []
    needle = (search or "").strip().lower()
    for i, sku in enumerate(f.skus):
        if cur["units"][i] == 0 and (before is None or before["units"][i] == 0):
            continue
        if needle and needle not in sku.lower() and needle not in f.product_names[i].lower():
            continue
        net = int(cur["net"][i])
        has_cost = np.isfinite(f.p_unit_cost[i])
        profit = round(net - cur["cost"][i]) if has_cost else None
        prev_net = int(before["net"][i]) if before is not None else None
        rows.append({
            "sku": sku,
            "name": f.product_names[i],
            "category": f.categories[f.p_category[i]],
            "net_sales_minor": net,
            "gross_sales_minor": int(cur["gross"][i]),
            "refunded_minor": int(cur["refund"][i]),
            "units": int(cur["units"][i]),
            "orders": int(cur["orders"][i]),
            "returned_units": int(cur["returned"][i]),
            "return_rate": ratio(int(cur["returned"][i]), int(cur["units"][i])),
            "share_of_net": ratio(net, total_net),
            "gross_profit_minor": profit,
            "gross_margin": ratio(profit, net) if profit is not None else None,
            "previous_net_sales_minor": prev_net,
            "growth_pct": change(net, prev_net)["pct"] if prev_net is not None else None,
            "stock_on_hand": None if not np.isfinite(f.p_stock[i]) else int(f.p_stock[i]),
        })
    key = {
        "net_sales": lambda r: r["net_sales_minor"],
        "units": lambda r: r["units"],
        "refunded": lambda r: r["refunded_minor"],
        "growth": lambda r: r["growth_pct"],
        "return_rate": lambda r: r["return_rate"],
        "margin": lambda r: r["gross_margin"],
    }[sort if sort in PRODUCT_SORTS else "net_sales"]
    present = [r for r in rows if key(r) is not None]
    missing = [r for r in rows if key(r) is None]  # always last, whatever the direction
    present.sort(key=lambda r: (key(r), r["sku"]), reverse=descending)
    ordered = present + missing
    return {"total": len(ordered), "offset": offset, "limit": limit, "sort": sort,
            "descending": descending, "items": ordered[offset: offset + limit]}


def pareto(f: StoreFacts, s: Scope) -> dict[str, Any]:
    """How concentrated sales are: share of net sales from the top 20% of selling products."""
    net = _per_product(f, s)["net"]
    selling = np.sort(net[net > 0])[::-1]
    if selling.size == 0:
        return {"selling_products": 0, "top_20pct_products": 0, "top_20pct_share": None}
    k = max(1, int(np.ceil(selling.size * 0.2)))
    return {"selling_products": int(selling.size), "top_20pct_products": k,
            "top_20pct_share": ratio(float(selling[:k].sum()), float(selling.sum()))}


def category_table(f: StoreFacts, s: Scope, prev: Scope | None) -> list[dict[str, Any]]:
    """Net sales by category under the same filters as the headline figures: with a category
    filter only that category's row, with a region filter only that region's sales, so the rows
    add up to the scope's net sales. `share_of_net` is the deliberately broader comparison: the
    share of all categories' net sales in the period (and region)."""
    rows = []
    store_net = totals(f, Scope(s.start, s.end_exclusive, None, s.region))["net_sales_minor"]
    for c in f.categories:
        if s.category and c != s.category:
            continue
        cur = totals(f, Scope(s.start, s.end_exclusive, c, s.region))
        before = totals(f, Scope(prev.start, prev.end_exclusive, c, prev.region)) if prev else None
        if cur["units"] == 0 and (before is None or before["units"] == 0):
            continue
        rows.append({
            "category": c,
            "net_sales_minor": cur["net_sales_minor"],
            "share_of_net": ratio(cur["net_sales_minor"], store_net),
            "orders": cur["orders"],
            "units": cur["units"],
            "refund_rate": cur["refund_rate"],
            "return_rate": cur["return_rate"],
            "gross_margin": cur["gross_margin"],
            "previous_net_sales_minor": before["net_sales_minor"] if before else None,
            "growth_pct": change(cur["net_sales_minor"], before["net_sales_minor"])["pct"] if before else None,
        })
    rows.sort(key=lambda r: -r["net_sales_minor"])
    return rows


def region_table(f: StoreFacts, s: Scope) -> list[dict[str, Any]]:
    """Sales by region under the same filters as the headline figures: with a region filter only
    that region's row. `share_of_net` is the deliberately broader comparison: the share of all
    regions' net sales in the period (and category)."""
    if not f.has_regions:
        return []
    rows = []
    for r in f.regions:
        t = totals(f, Scope(s.start, s.end_exclusive, s.category, r))
        if t["orders_placed"] == 0:
            continue
        rows.append({"region": r, "net_sales_minor": t["net_sales_minor"], "orders": t["orders"],
                     "customers": t["customers"], "aov_minor": t["aov_minor"],
                     "cancellation_rate": t["cancellation_rate"], "refund_rate": t["refund_rate"]})
    total = sum(r["net_sales_minor"] for r in rows)
    for r in rows:
        r["share_of_net"] = ratio(r["net_sales_minor"], total)
    if s.region:
        rows = [r for r in rows if r["region"] == s.region]
    rows.sort(key=lambda r: -r["net_sales_minor"])
    return rows


def status_distribution(f: StoreFacts, s: Scope) -> list[dict[str, Any]]:
    placed = order_mask(f, s, eligible=False)
    counts = np.bincount(f.o_status[placed], minlength=len(STATUSES))
    total = int(counts.sum())
    return [{"status": st, "orders": int(counts[i]), "share": ratio(int(counts[i]), total)}
            for i, st in enumerate(STATUSES)]


def basket_sizes(f: StoreFacts, s: Scope) -> list[dict[str, Any]]:
    lm = line_mask(f, s)
    per_order = np.bincount(f.l_order[lm], minlength=f.o_day.size)
    sizes = per_order[per_order > 0]
    total = int(sizes.size)
    out = []
    for k in (1, 2, 3, 4):
        n = int(np.sum(sizes == k))
        out.append({"lines": str(k), "orders": n, "share": ratio(n, total)})
    n = int(np.sum(sizes >= 5))
    out.append({"lines": "5+", "orders": n, "share": ratio(n, total)})
    return out


def cohorts(f: StoreFacts, end_exclusive: date, months: int = 12) -> dict[str, Any]:
    """Monthly acquisition cohorts: share of each cohort buying again k months after their first
    order month. Store-wide (filters do not apply: a cohort is about the customer)."""
    if not f.has_customers:
        return {"available": False, "cohorts": []}
    m = f.o_eligible & (f.o_customer >= 0) & (f.o_day < end_exclusive.toordinal())
    cust = f.o_customer[m]
    day = f.o_day[m]
    month_of = _month_index(day)
    first_month = np.full(len(f.customers), np.iinfo(np.int64).max, dtype=np.int64)
    np.minimum.at(first_month, cust, month_of)
    last_month = int(month_of.max()) if month_of.size else 0
    end_day = date.fromordinal(end_exclusive.toordinal() - 1)
    rows = []
    for cm in range(last_month - months + 1, last_month + 1):
        members = np.flatnonzero(first_month == cm)
        if members.size == 0:
            continue
        member_set = np.zeros(len(f.customers), dtype=bool)
        member_set[members] = True
        active_by_offset = []
        for k in range(last_month - cm + 1):
            buyers = np.unique(cust[(month_of == cm + k) & member_set[cust]])
            active_by_offset.append(ratio(int(buyers.size), int(members.size)))
        y, mo = divmod(cm, 12)
        rows.append({"cohort": f"{y:04d}-{mo + 1:02d}", "customers": int(members.size), "retention": active_by_offset})
    return {"available": True, "cohorts": rows, "partial_last_month": end_day.day < 28}


def _month_index(days: np.ndarray) -> np.ndarray:
    out = np.empty_like(days)
    cache: dict[int, int] = {}
    for i, d in enumerate(days):
        v = cache.get(int(d))
        if v is None:
            dt = date.fromordinal(int(d))
            v = cache[int(d)] = dt.year * 12 + dt.month - 1
        out[i] = v
    return out


def customer_value(f: StoreFacts, end_exclusive: date) -> dict[str, Any]:
    """Historical customer value up to the period end (not a prediction)."""
    if not f.has_customers:
        return {"available": False}
    lm = f.o_eligible[f.l_order] & (f.o_customer[f.l_order] >= 0) & (f.o_day[f.l_order] < end_exclusive.toordinal())
    net = f.l_gross[lm] - f.l_discount[lm] - f.l_refund[lm]
    per_cust = np.bincount(f.o_customer[f.l_order[lm]], weights=net, minlength=len(f.customers))
    om = f.o_eligible & (f.o_customer >= 0) & (f.o_day < end_exclusive.toordinal())
    orders = np.bincount(f.o_customer[om], minlength=len(f.customers))
    buyers = orders > 0
    n = int(buyers.sum())
    if n == 0:
        return {"available": True, "customers": 0, "avg_net_per_customer_minor": None,
                "avg_orders_per_customer": None, "median_net_per_customer_minor": None}
    values = per_cust[buyers]
    return {
        "available": True,
        "customers": n,
        "avg_net_per_customer_minor": round(values.mean()),
        "median_net_per_customer_minor": round(float(np.median(values))),
        "avg_orders_per_customer": round(float(orders[buyers].mean()), 2),
        "top_10pct_share": ratio(float(np.sort(values)[::-1][: max(1, n // 10)].sum()), float(values.sum())),
    }
