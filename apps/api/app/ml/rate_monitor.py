"""Rate and volume monitors: cancellation rate, refund rate and order volume (rate-1.0.0).

These complement the net sales / units detector (app.ml.anomaly, benchmarked separately) with
the rates a merchant watches. All run on StoreFacts in the store's local days.

cancellation_rate   store, daily: canceled orders / all orders placed that day.
                    Expected: the pooled rate over the previous 28 days. Binomial z-score.
                    Alert: z >= 4, at least 30 orders, rate >= 1.5x expected and >= expected + 2 pp.
refund_rate         per product, 7-day windows by sale date: lines later refunded / lines sold.
                    Expected: the product's rate over the 90 days before the window (its category's
                    rate when the product sold fewer than 50 lines there). Binomial z-score.
                    Alert: z >= 4, at least 5 refunded lines, rate >= 2x expected and >= +10 pp.
                    Windows whose sales are younger than 21 days are skipped: refunds arrive up
                    to three weeks after the sale, so a recent window always looks clean.
                    A run of overlapping flagged windows is reported once, on its first day.
order_count         store, daily: orders placed (every status).
                    Expected: the median of the same weekday over the previous 8 weeks.
                    Scale: max(sqrt(expected), 1.4826 x MAD of those weekdays).
                    Alert: |z| >= 5 and |deviation| >= 30%.

Every alert carries contributing factors (the segments that account for most of the excess,
by region, category or product) and investigation steps. Contributors are where the change was
concentrated, not proof of its cause.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import numpy as np

from app.services.analytics.facts import STATUSES, StoreFacts

VERSION = "rate-1.0.0"
CANCELED = STATUSES.index("canceled")

CANCEL_LOOKBACK = 28
CANCEL_MIN_ORDERS = 30
CANCEL_Z = 4.0
CANCEL_MIN_RATIO = 1.5
CANCEL_MIN_ABS = 0.02

REFUND_WINDOW = 7
REFUND_BASELINE_DAYS = 90
REFUND_MATURITY_DAYS = 21
REFUND_MIN_LINES = 50
REFUND_MIN_REFUNDED = 5
REFUND_Z = 4.0
REFUND_MIN_RATIO = 2.0
REFUND_MIN_ABS = 0.10

ORDERS_WEEKS = 8
ORDERS_Z = 5.0
ORDERS_MIN_DEV = 0.30

STEPS = {
    "cancellation_rate": [
        ("Open the day's canceled orders and look for a shared reason: payment failures, delivery "
        "areas, or one product."),
        "Check courier, payment-gateway and storefront status for that day.",
        "Compare with the regions and categories listed as contributors.",
    ],
    "refund_rate": [
        "Read the refund reasons and customer messages for this product in the window.",
        "Check the batch, supplier or listing changes around the window's start.",
        "Hold or inspect remaining stock if a defect is confirmed.",
    ],
    "order_count_drop": [
        "Check checkout, payment and site uptime for that day.",
        "Look for a stopped campaign, an ads budget cap or a listing that went offline.",
        "See whether the drop is limited to the regions or categories listed.",
    ],
    "order_count_spike": [
        "Find the source of the traffic: a campaign, a mention or a marketplace feature.",
        "Check that stock and fulfilment can absorb the extra orders.",
        "Watch the next days' cancellations and refunds for fraud or mistaken pricing.",
    ],
}


@dataclass
class RateAlert:
    day: int
    metric: str
    scope_type: str
    scope_key: str
    observed: float
    expected: float
    z: float
    evidence: dict[str, Any] = field(default_factory=dict)

    @property
    def event_date(self) -> date:
        return date.fromordinal(self.day)


def _binomial_z(successes: float, trials: float, p: float) -> float:
    if trials <= 0 or p <= 0 or p >= 1:
        return 0.0
    return (successes - trials * p) / math.sqrt(trials * p * (1 - p))


def _top_excess(labels: list[str], observed: np.ndarray, expected: np.ndarray, top: int = 3) -> list[dict[str, Any]]:
    """Segments ranked by their share of the total excess (observed - expected)."""
    excess = observed - expected
    total = excess.sum()
    if total == 0:
        return []
    sign = 1 if total > 0 else -1
    order = np.argsort(-sign * excess)
    out = []
    for i in order[:top]:
        if sign * excess[i] <= 0:
            break
        out.append({"segment": labels[i], "observed": round(float(observed[i]), 2),
                    "expected": round(float(expected[i]), 2), "share_of_change": round(float(excess[i] / total), 3)})
    return out


def _segment_breakdown(f: StoreFacts, day: int, base_lo: int, kind: str) -> dict[str, list[dict[str, Any]]]:
    """Where a store-level change on `day` was concentrated, vs the baseline days [base_lo, day)."""
    out: dict[str, list[dict[str, Any]]] = {}
    on_day = f.o_day == day
    base = (f.o_day >= base_lo) & (f.o_day < day)
    base_days = max(1, day - base_lo)
    dims: list[tuple[str, np.ndarray, list[str]]] = []
    if f.regions:
        dims.append(("region", f.o_region, f.regions))
    # Category of an order: its first line's product category.
    first_line = np.full(len(f.o_day), -1)
    rev = np.arange(len(f.l_order))[::-1]  # assigning in reverse leaves each order's first line
    first_line[f.l_order[rev]] = f.p_category[f.l_product[rev]]
    dims.append(("category", first_line, f.categories))
    for name, codes, labels in dims:
        k = len(labels)
        valid = codes >= 0
        if kind == "cancellation_rate":
            day_orders = np.bincount(codes[on_day & valid], minlength=k)
            day_cancel = np.bincount(codes[on_day & valid & (f.o_status == CANCELED)], minlength=k)
            b_orders = np.bincount(codes[base & valid], minlength=k)
            b_cancel = np.bincount(codes[base & valid & (f.o_status == CANCELED)], minlength=k)
            rate = np.divide(b_cancel, b_orders, out=np.zeros(k), where=b_orders > 0)
            out[name] = _top_excess(labels, day_cancel.astype(float), day_orders * rate)
        else:  # order volume: the day vs the segment's average day in the baseline
            day_orders = np.bincount(codes[on_day & valid], minlength=k).astype(float)
            expected = np.bincount(codes[base & valid], minlength=k) / base_days
            out[name] = _top_excess(labels, day_orders, expected)
    return out


def cancellation_alerts(f: StoreFacts, start: int, end: int) -> list[RateAlert]:
    lo = int(f.o_day.min())
    n = end - lo
    orders = np.bincount(f.o_day - lo, minlength=n)[:n].astype(float)
    canceled = np.bincount(f.o_day[f.o_status == CANCELED] - lo, minlength=n)[:n].astype(float)
    c_orders = np.r_[0, np.cumsum(orders)]
    c_cancel = np.r_[0, np.cumsum(canceled)]
    alerts = []
    for i in range(max(CANCEL_LOOKBACK, start - lo), n):
        trials = orders[i]
        if trials < CANCEL_MIN_ORDERS:
            continue
        b_orders = c_orders[i] - c_orders[i - CANCEL_LOOKBACK]
        if b_orders < CANCEL_LOOKBACK * 5:
            continue
        p = (c_cancel[i] - c_cancel[i - CANCEL_LOOKBACK]) / b_orders
        p = min(max(p, 1e-4), 0.999)
        rate = canceled[i] / trials
        z = _binomial_z(canceled[i], trials, p)
        if z >= CANCEL_Z and rate >= p * CANCEL_MIN_RATIO and rate >= p + CANCEL_MIN_ABS:
            day = lo + i
            alerts.append(RateAlert(day, "cancellation_rate", "store", "all", round(rate, 4), round(p, 4), z, {
                "canceled_orders": int(canceled[i]), "orders": int(trials),
                "baseline": f"pooled rate over the previous {CANCEL_LOOKBACK} days",
                "contributors": _segment_breakdown(f, day, day - CANCEL_LOOKBACK, "cancellation_rate"),
                "investigation_steps": STEPS["cancellation_rate"],
            }))
    return alerts


def refund_alerts(f: StoreFacts, start: int, end: int) -> list[RateAlert]:
    last_mature = end - REFUND_MATURITY_DAYS  # windows must end on or before this day
    lm = f.o_eligible[f.l_order]
    day = f.o_day[f.l_order][lm]
    prod = f.l_product[lm]
    refunded = (f.l_refund[lm] > 0).astype(float)
    if day.size == 0:
        return []
    lo = int(day.min())
    n = last_mature - lo
    if n <= REFUND_BASELINE_DAYS + REFUND_WINDOW:
        return []
    n_prod, n_cat = len(f.skus), len(f.categories)
    sold = np.zeros((n_prod, n + 1))
    back = np.zeros((n_prod, n + 1))
    keep = day - lo < n
    np.add.at(sold, (prod[keep], day[keep] - lo + 1), 1)
    np.add.at(back, (prod[keep], day[keep] - lo + 1), refunded[keep])
    c_sold, c_back = np.cumsum(sold, axis=1), np.cumsum(back, axis=1)
    cat_of = f.p_category
    cat_sold = np.zeros((n_cat, n + 1))
    cat_back = np.zeros((n_cat, n + 1))
    np.add.at(cat_sold, cat_of, c_sold)
    np.add.at(cat_back, cat_of, c_back)
    alerts: list[RateAlert] = []
    flagged_until = np.full(n_prod, -1)
    episode: dict[int, int] = {}
    first = max(REFUND_BASELINE_DAYS, start - lo)
    for w_start in range(first, n - REFUND_WINDOW + 1):
        w_end = w_start + REFUND_WINDOW
        b_lo = w_start - REFUND_BASELINE_DAYS
        w_sold = c_sold[:, w_end] - c_sold[:, w_start]
        w_back = c_back[:, w_end] - c_back[:, w_start]
        b_sold = c_sold[:, w_start] - c_sold[:, b_lo]
        b_back = c_back[:, w_start] - c_back[:, b_lo]
        cb_sold = cat_sold[cat_of, w_start] - cat_sold[cat_of, b_lo]
        cb_back = cat_back[cat_of, w_start] - cat_back[cat_of, b_lo]
        own = b_sold >= REFUND_MIN_LINES
        p = np.where(own, b_back / np.maximum(b_sold, 1), cb_back / np.maximum(cb_sold, 1))
        p = np.clip(p, 0.005, 0.95)
        rate = w_back / np.maximum(w_sold, 1)
        z = (w_back - w_sold * p) / np.sqrt(np.maximum(w_sold * p * (1 - p), 1e-9))
        hit = (w_back >= REFUND_MIN_REFUNDED) & (z >= REFUND_Z) & (rate >= p * REFUND_MIN_RATIO) & \
              (rate >= p + REFUND_MIN_ABS)
        for j in np.flatnonzero(hit):
            if flagged_until[j] >= w_start:  # same episode as an earlier window: extend it
                flagged_until[j] = w_end
                alerts[episode[j]].evidence["flagged_through"] = date.fromordinal(lo + w_end - 1).isoformat()
                continue
            flagged_until[j] = w_end
            episode[j] = len(alerts)
            alerts.append(RateAlert(lo + w_start, "refund_rate", "sku", f.skus[j], round(float(rate[j]), 4),
                                    round(float(p[j]), 4), float(z[j]), {
                "window_days": REFUND_WINDOW, "refunded_lines": int(w_back[j]), "lines_sold": int(w_sold[j]),
                "baseline": f"{'this product' if own[j] else 'its category'} over the previous "
                            f"{REFUND_BASELINE_DAYS} days",
                "product_name": f.product_names[j], "category": f.categories[cat_of[j]],
                "flagged_through": date.fromordinal(lo + w_end - 1).isoformat(),
                "maturity_note": f"Only sales at least {REFUND_MATURITY_DAYS} days old are checked.",
                "contributors": {"product": [{"segment": f.skus[j], "observed": int(w_back[j]),
                                              "expected": round(float(w_sold[j] * p[j]), 2),
                                              "share_of_change": 1.0}]},
                "investigation_steps": STEPS["refund_rate"],
            }))
    return alerts


def order_volume_alerts(f: StoreFacts, start: int, end: int) -> list[RateAlert]:
    lo = int(f.o_day.min())
    n = end - lo
    orders = np.bincount(f.o_day - lo, minlength=n)[:n].astype(float)
    alerts = []
    for i in range(max(7 * ORDERS_WEEKS, start - lo), n):
        prior = orders[i - 7 * ORDERS_WEEKS: i: 7]
        expected = float(np.median(prior))
        if expected < 10:
            continue
        mad = float(np.median(np.abs(prior - expected))) * 1.4826
        scale = max(math.sqrt(expected), mad)
        z = (orders[i] - expected) / scale
        dev = (orders[i] - expected) / expected
        if abs(z) >= ORDERS_Z and abs(dev) >= ORDERS_MIN_DEV:
            day = lo + i
            kind = "order_count_spike" if dev > 0 else "order_count_drop"
            alerts.append(RateAlert(day, "order_count", "store", "all", float(orders[i]), round(expected, 1), z, {
                "baseline": f"median of the same weekday over the previous {ORDERS_WEEKS} weeks",
                "contributors": _segment_breakdown(f, day, day - 28, "order_count"),
                "investigation_steps": STEPS[kind],
            }))
    return alerts


def detect(f: StoreFacts, start: int | None = None, end: int | None = None) -> list[RateAlert]:
    """Alerts for days in [start, end); end defaults to the day after the last order."""
    if len(f.o_day) == 0:
        return []
    end = int(f.o_day.max()) + 1 if end is None else end
    start = int(f.o_day.min()) if start is None else start
    alerts = cancellation_alerts(f, start, end) + refund_alerts(f, start, end) + order_volume_alerts(f, start, end)
    for a in alerts:
        dev = (a.observed - a.expected) / a.expected if a.expected else None
        a.evidence.update({
            "rule": "rate_monitor", "detector": "rate_monitor", "model_version": VERSION,
            "direction": "spike" if a.observed > a.expected else "drop",
            "deviation_pct": None if dev is None else round(dev * 100, 2),
            "z": round(a.z, 2),
            "note": "Compared with this store's own recent history. Contributors show where the change "
                    "was concentrated, not its cause.",
        })
    return sorted(alerts, key=lambda a: (a.day, a.metric, a.scope_key))


def severity(alert: RateAlert) -> str:
    z = abs(alert.z)
    return "high" if z >= 8 else "medium" if z >= 5.5 else "low"
