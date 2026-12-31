"""Automated business insights: a ranked list of findings computed from the store's own data.

Every insight is produced by a fixed rule over the analytics facts and the latest model runs
(no language model is involved), carries the figures it is based on and an `evidence` pointer
to the screen or endpoint that shows them, and says what it cannot tell. Rules only fire past
materiality floors, so a quiet store gets few or no insights rather than noise.

Periods: the latest 28 complete days vs the 28 before them. Refund comparisons use sales that
are at least 21 days old, because refunds arrive up to three weeks after the sale.
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Anomaly, CustomerScore, Store
from app.services import intelligence
from app.services.analytics import metrics as m
from app.services.analytics.facts import StoreFacts, get_facts

PERIOD_DAYS = 28
REFUND_MATURITY_DAYS = 21
MIN_NET_CHANGE = 0.05     # 5% revenue move
MIN_CATEGORY_SHARE = 0.25  # a category must explain a quarter of the store's move
MIN_RATE_MOVE_PP = 0.01   # one percentage point
PRIORITY = {"high": 0, "medium": 1, "low": 2}


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{x * 100:.1f}%"


def _money(minor: float, currency: str) -> str:
    return f"{currency} {minor / 100:,.0f}"


def _figures_link(section: str, scope: m.Scope, **extra: Any) -> dict[str, Any]:
    """Where an insight's figures are on the analytics screen: the section, the exact period and
    the comparison the rule used, so following the link reproduces the same numbers."""
    return {"screen": f"analytics/{section}", "start": scope.start.isoformat(),
            "end": scope.end_exclusive.isoformat(), "compare": "previous", **extra}


def _insight(kind: str, priority: str, title: str, detail: str, figures: dict[str, Any], evidence: dict[str, Any],
             action: str | None = None, caveat: str | None = None) -> dict[str, Any]:
    return {"kind": kind, "priority": priority, "title": title, "detail": detail, "figures": figures,
            "evidence": evidence, "suggested_action": action, "caveat": caveat}


def _revenue(f: StoreFacts, cur: m.Scope, prev: m.Scope, currency: str) -> list[dict[str, Any]]:
    a, b = m.totals(f, cur), m.totals(f, prev)
    if not b["net_sales_minor"]:
        return []
    pct = (a["net_sales_minor"] - b["net_sales_minor"]) / abs(b["net_sales_minor"])
    if abs(pct) < MIN_NET_CHANGE:
        return []
    # Split the move into order count and order value (log decomposition: the two parts add up).
    drivers = {}
    if a["orders"] and b["orders"] and (a["aov_minor"] or 0) > 0 and (b["aov_minor"] or 0) > 0 \
            and a["net_sales_minor"] > 0 and b["net_sales_minor"] > 0:
        total = math.log(a["net_sales_minor"] / b["net_sales_minor"])
        if total:
            drivers = {"orders": round(math.log(a["orders"] / b["orders"]) / total, 3),
                       "order_value": round(math.log(a["aov_minor"] / b["aov_minor"]) / total, 3)}
    lead = max(drivers, key=lambda k: abs(drivers[k])) if drivers else None
    why = {"orders": "mostly from the number of orders", "order_value": "mostly from the value per order"}.get(lead, "")
    up = pct > 0
    return [_insight(
        "revenue_change", "high" if abs(pct) >= 0.15 else "medium",
        f"Net sales {'up' if up else 'down'} {abs(pct) * 100:.1f}% on the previous 28 days",
        f"{_money(a['net_sales_minor'], currency)} vs {_money(b['net_sales_minor'], currency)}"
        f"{', ' + why if why else ''}: orders {a['orders']:,} vs {b['orders']:,}, average order "
        f"{_money(a['aov_minor'] or 0, currency)} vs {_money(b['aov_minor'] or 0, currency)}.",
        {"net_sales_minor": a["net_sales_minor"], "previous_net_sales_minor": b["net_sales_minor"],
         "change_pct": round(pct * 100, 2), "orders": a["orders"], "previous_orders": b["orders"],
         "aov_minor": a["aov_minor"], "previous_aov_minor": b["aov_minor"], "driver_shares": drivers},
        _figures_link("revenue", cur),
        None if up else "Check the categories below and the alerts list for the days the drop came from.",
    )]


def _categories(f: StoreFacts, cur: m.Scope, prev: m.Scope, currency: str) -> list[dict[str, Any]]:
    rows = m.category_table(f, cur, prev)
    store_delta = sum(r["net_sales_minor"] - (r["previous_net_sales_minor"] or 0) for r in rows)
    out = []
    if store_delta == 0:
        return out
    for r in rows:
        delta = r["net_sales_minor"] - (r["previous_net_sales_minor"] or 0)
        share = delta / store_delta
        if share >= MIN_CATEGORY_SHARE and abs(r["growth_pct"] or 0) >= 10:
            up = delta > 0
            out.append(_insight(
                "category_driver", "medium",
                f"{r['category']} {'drove' if (store_delta > 0) == up else 'held back'} the change "
                f"({r['growth_pct']:+.1f}%)",
                f"{r['category']} moved {_money(delta, currency)}, {share * 100:.0f}% of the store's net change "
                f"of {_money(store_delta, currency)}.",
                {"category": r["category"], "delta_minor": delta, "share_of_change": round(share, 3),
                 "growth_pct": r["growth_pct"]},
                _figures_link("revenue", cur, focus=r["category"]),
            ))
    return out[:3]


def _rates(f: StoreFacts, cur: m.Scope, prev: m.Scope) -> list[dict[str, Any]]:
    out = []
    a, b = m.totals(f, cur), m.totals(f, prev)
    ca, cb = a["cancellation_rate"], b["cancellation_rate"]
    if ca is not None and cb is not None and ca - cb >= MIN_RATE_MOVE_PP and ca >= cb * 1.25:
        out.append(_insight(
            "cancellation_rate", "high" if ca - cb >= 0.03 else "medium",
            f"Cancellations rose to {_pct(ca)} of orders (from {_pct(cb)})",
            f"{a['canceled_orders']:,} of {a['orders_placed']:,} orders placed were canceled in the last 28 days.",
            {"cancellation_rate": ca, "previous_cancellation_rate": cb, "canceled_orders": a["canceled_orders"]},
            _figures_link("orders", cur),
            "Look at the cancellation alerts and the regions with the highest cancellation rate.",
        ))
    # Refunds: shift both windows back so their refunds have had time to arrive.
    lag = timedelta(days=REFUND_MATURITY_DAYS)
    ma = m.totals(f, m.Scope(cur.start - lag, cur.end_exclusive - lag))
    mb = m.totals(f, m.Scope(prev.start - lag, prev.end_exclusive - lag))
    ra, rb = ma["refund_rate"], mb["refund_rate"]
    if ra is not None and rb is not None and ra - rb >= MIN_RATE_MOVE_PP and ra >= rb * 1.25:
        out.append(_insight(
            "refund_rate", "medium",
            f"Refunds rose to {_pct(ra)} of gross sales (from {_pct(rb)})",
            f"For sales from {(cur.start - lag).isoformat()} to {(cur.end_exclusive - lag - timedelta(days=1)).isoformat()}, "
            "compared with the 28 days before.",
            {"refund_rate": ra, "previous_refund_rate": rb},
            # The matured windows the rule compared, on the overview (store refund rate and change).
            _figures_link("overview", m.Scope(cur.start - lag, cur.end_exclusive - lag)),
            "Sort products by refunds to find which items are coming back.",
            f"Uses sales at least {REFUND_MATURITY_DAYS} days old; newer sales have not had time to be refunded.",
        ))
    return out


def _customers(db: Session, store: Store, f: StoreFacts, cur: m.Scope, prev: m.Scope, currency: str) -> list[dict]:
    out = []
    if not f.has_customers:
        return out
    a, b = m.totals(f, cur), m.totals(f, prev)
    if b["new_customers"] and a["new_customers"] is not None:
        pct = (a["new_customers"] - b["new_customers"]) / b["new_customers"]
        if abs(pct) >= 0.15 and abs(a["new_customers"] - b["new_customers"]) >= 10:
            out.append(_insight(
                "new_customers", "medium",
                f"New customers {'up' if pct > 0 else 'down'} {abs(pct) * 100:.0f}%",
                f"{a['new_customers']:,} first-time buyers in the last 28 days vs {b['new_customers']:,} before.",
                {"new_customers": a["new_customers"], "previous_new_customers": b["new_customers"]},
                _figures_link("customers", cur),
                None if pct > 0 else "Review acquisition campaigns and first-order offers for the period.",
            ))
    seg = intelligence.latest_run(db, store, "customer_segmentation")
    churn = intelligence.latest_run(db, store, "churn_prediction")
    if seg is not None and churn is not None:
        threshold = churn.metrics and next((r["test"]["threshold"] for r in churn.metrics.get("models", [])
                                            if r["model"] == churn.algorithm), None)
        if threshold is not None:
            n, value = db.execute(
                select(func.count(), func.coalesce(func.sum(CustomerScore.monetary_minor), 0))
                .where(CustomerScore.run_id == seg.id, CustomerScore.churn_probability >= threshold,
                       CustomerScore.frequency >= 2, CustomerScore.recency_days <= 180)
            ).one()
            if n:
                out.append(_insight(
                    "churn_risk", "high" if n >= 50 else "medium",
                    f"{n:,} repeat customers are likely to lapse",
                    f"Repeat buyers active in the last 180 days whose churn score is above the model's decision "
                    f"threshold ({threshold:.2f}); together they have spent {_money(int(value), currency)}.",
                    {"customers": n, "lifetime_value_minor": int(value), "threshold": threshold,
                     "model": churn.algorithm},
                    {"screen": "customers", "filter": "at_risk"},
                    "Reach out to the highest-value ones first: a win-back offer or a check-in.",
                    "Scores reflect past purchase patterns; they are probabilities, not certainties.",
                ))
    return out


def _inventory(db: Session, store: Store) -> list[dict[str, Any]]:
    inv = intelligence.inventory(db, store)
    if not inv.get("available"):
        return []
    c = inv["counts"]
    urgent = c.get("out_of_stock", 0) + c.get("reorder_now", 0)
    out = []
    if urgent:
        names = [r["name"] for r in inv["items"] if r["status"] in ("out_of_stock", "reorder_now")][:3]
        out.append(_insight(
            "inventory_reorder", "high" if c.get("out_of_stock", 0) else "medium",
            f"{urgent} product{'s' if urgent != 1 else ''} at or below the reorder point",
            f"Including {', '.join(names)}. Stock will not last the supplier lead time at the current sales rate.",
            {"out_of_stock": c.get("out_of_stock", 0), "reorder_now": c.get("reorder_now", 0)},
            {"screen": "inventory", "status": "reorder_now"},
            "Place replenishment orders for the listed quantities.",
            "Assumes the last 28 days' sales rate continues and lead times are as imported.",
        ))
    if c.get("overstock", 0) + c.get("not_selling", 0) >= 5:
        out.append(_insight(
            "inventory_overstock", "low",
            f"{c.get('overstock', 0) + c.get('not_selling', 0)} products are tying up stock",
            f"{c.get('overstock', 0)} have more than 120 days of cover and {c.get('not_selling', 0)} did not "
            "sell in the last 28 days.",
            {"overstock": c.get("overstock", 0), "not_selling": c.get("not_selling", 0)},
            {"screen": "inventory", "status": "overstock"},
            "Consider bundling or discounting them, and pausing reorders.",
        ))
    return out


def _basket(db: Session, store: Store) -> list[dict[str, Any]]:
    rules = intelligence.basket_rules(db, store, limit=3)
    if not rules.get("available") or not rules["rules"]:
        return []
    r = rules["rules"][0]
    return [_insight(
        "basket_pair", "low",
        f"{r['a_name']} and {r['b_name']} sell together",
        f"Bought in the same order {r['orders_together']:,} times, {r['lift']:.1f}x more often than chance; "
        f"{r['confidence_a_to_b'] * 100:.0f}% of {r['a_name']} orders include {r['b_name']}.",
        {k: r[k] for k in ("a_sku", "b_sku", "orders_together", "support", "confidence_a_to_b", "lift")},
        {"screen": "customers", "section": "basket"},
        "Try a bundle or a 'bought together' recommendation.",
        "Co-purchase, not proof that one product sells the other.",
    )]


def _alerts(db: Session, store: Store, since: date) -> list[dict[str, Any]]:
    rows = db.execute(
        select(Anomaly).where(Anomaly.store_id == store.id, Anomaly.status == "open",
                              Anomaly.is_backfill.is_(False), Anomaly.event_date >= since,
                              Anomaly.severity.in_(("high", "medium")))
        .order_by(Anomaly.score.desc()).limit(3)
    ).scalars().all()
    return [_insight(
        "open_alert", a.severity,
        f"Open alert: {a.metric.replace('_minor', '').replace('_', ' ')} on {a.event_date.isoformat()}",
        f"Observed {a.observed:g} against an expected {a.expected:g} ({a.scope_type} {a.scope_key}).",
        {"anomaly_id": str(a.id), "metric": a.metric, "observed": a.observed, "expected": a.expected,
         "score": a.score},
        {"screen": "alerts", "anomaly_id": str(a.id)},
        "Open the alert to see contributors and investigation steps.",
    ) for a in rows]


def build_insights(db: Session, store: Store) -> dict[str, Any]:
    f = get_facts(db, store)
    rng = f.day_range()
    if rng is None:
        return {"available": False, "reason": "No eligible orders yet.", "insights": []}
    end = rng[1] + timedelta(days=1)
    cur = m.Scope(end - timedelta(days=PERIOD_DAYS), end)
    prev = m.Scope(cur.start - timedelta(days=PERIOD_DAYS), cur.start)
    if prev.start < rng[0]:
        return {"available": False, "reason": "Needs at least 56 days of orders to compare two periods.",
                "insights": []}
    items = (
        _revenue(f, cur, prev, store.currency) + _categories(f, cur, prev, store.currency) + _rates(f, cur, prev)
        + _customers(db, store, f, cur, prev, store.currency) + _inventory(db, store) + _basket(db, store)
        + _alerts(db, store, cur.start)
    )
    items.sort(key=lambda i: PRIORITY[i["priority"]])
    for k, item in enumerate(items, start=1):
        item["rank"] = k
    return {
        "available": True,
        "period": cur.describe(),
        "compared_with": prev.describe(),
        "insights": items,
        "method": "Fixed rules over the store's own data with materiality floors; no language model. Each "
                  "insight links to the screen that shows its figures.",
    }
