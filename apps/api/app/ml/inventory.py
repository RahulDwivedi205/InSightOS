"""Inventory intelligence: days of cover, reorder points, safety stock and replenishment.

Needs products.csv stock_on_hand (current units in stock) and, for reorder points,
lead_time_days (supplier lead time). Products missing either are listed as such, never guessed.

For each product, with daily demand measured on the last `window` days of eligible sales
(a day without sales counts as zero):
    mean_daily       average units sold per day
    sd_daily         standard deviation of daily units
    days_of_cover    stock_on_hand / mean_daily
    safety_stock     z x sd_daily x sqrt(lead_time)          (z = 1.645 for a 95% service level)
    reorder_point    mean_daily x lead_time + safety_stock
    order_quantity   max(0, reorder_point + mean_daily x review_days - stock_on_hand), rounded up
Status, first match wins:
    out_of_stock     stock 0 while the product is selling
    reorder_now      stock at or below the reorder point
    watch            fewer days of cover than lead time + review period
    overstock        more than 120 days of cover
    not_selling      stock on hand and no sales in the window
    healthy          everything else
Assumptions (shown with the results): demand in the window continues at the same rate, daily
demand is roughly normal, lead times are as stated, and sold units understate demand on days a
product was out of stock (stockouts are not recorded).
"""

from __future__ import annotations

import math
from datetime import date
from typing import Any

import numpy as np

from app.services.analytics.facts import StoreFacts

SERVICE_LEVEL_Z = 1.645
REVIEW_DAYS = 14
OVERSTOCK_DAYS = 120
STATUS_ORDER = ("out_of_stock", "reorder_now", "watch", "overstock", "not_selling", "healthy")
ASSUMPTIONS = [
    "Demand over the last 28 days continues at the same daily rate.",
    "Daily demand is treated as roughly normal (safety stock uses a 95% service level, z = 1.645).",
    "Supplier lead times are as imported (products.csv lead_time_days).",
    "Stockout days are not recorded, so sold units can understate real demand for products that ran out.",
    f"Order quantities cover the lead time plus a {REVIEW_DAYS}-day review period.",
]


def inventory_status(f: StoreFacts, as_of: int, window: int = 28) -> dict[str, Any]:
    if not f.has_stock:
        return {"available": False, "reason": "No stock levels were imported (products.csv stock_on_hand).",
                "items": [], "assumptions": ASSUMPTIONS}
    lm = f.o_eligible[f.l_order] & (f.o_day[f.l_order] >= as_of - window) & (f.o_day[f.l_order] < as_of)
    day_idx = f.o_day[f.l_order[lm]] - (as_of - window)
    n = len(f.skus)
    daily = np.zeros((n, window))
    np.add.at(daily, (f.l_product[lm], day_idx), f.l_qty[lm])
    mean = daily.mean(axis=1)
    sd = daily.std(axis=1, ddof=1)
    items = []
    for i in range(n):
        if not np.isfinite(f.p_stock[i]):
            continue
        stock = float(f.p_stock[i])
        lead = float(f.p_lead_time[i])
        mu, sigma = float(mean[i]), float(sd[i])
        cover = stock / mu if mu > 0 else None
        if np.isfinite(lead):
            safety = SERVICE_LEVEL_Z * sigma * math.sqrt(lead)
            rop = mu * lead + safety
            qty = max(0, math.ceil(rop + mu * REVIEW_DAYS - stock)) if mu > 0 else 0
        else:
            safety = rop = None
            qty = None
        if stock == 0 and mu > 0:
            status = "out_of_stock"
        elif rop is not None and mu > 0 and stock <= rop:
            status = "reorder_now"
        elif cover is not None and np.isfinite(lead) and cover < lead + REVIEW_DAYS:
            status = "watch"
        elif cover is not None and cover > OVERSTOCK_DAYS:
            status = "overstock"
        elif mu == 0 and stock > 0:
            status = "not_selling"
        else:
            status = "healthy"
        items.append({
            "sku": f.skus[i], "name": f.product_names[i], "category": f.categories[f.p_category[i]],
            "stock_on_hand": int(stock), "lead_time_days": None if not np.isfinite(lead) else int(lead),
            "mean_daily_units": round(mu, 3), "sd_daily_units": round(sigma, 3),
            "days_of_cover": None if cover is None else round(cover, 1),
            "stockout_date": None if cover is None else date.fromordinal(as_of + int(cover)).isoformat(),
            "safety_stock": None if safety is None else round(safety, 1),
            "reorder_point": None if rop is None else round(rop, 1),
            "order_quantity": qty, "status": status,
        })
    rank = {s: k for k, s in enumerate(STATUS_ORDER)}
    items.sort(key=lambda r: (rank[r["status"]], r["days_of_cover"] if r["days_of_cover"] is not None else 1e9,
                              -r["mean_daily_units"]))
    counts = {s: sum(1 for r in items if r["status"] == s) for s in STATUS_ORDER}
    return {
        "available": True,
        "as_of": date.fromordinal(as_of).isoformat(),
        "window_days": window,
        "counts": counts,
        "missing_lead_time": sum(1 for r in items if r["lead_time_days"] is None),
        "items": items,
        "assumptions": ASSUMPTIONS,
    }
