"""Grounded analyst: classify intent, resolve the period, call allowlisted read-only tools,
and render answers whose every number comes from tool output (PRD §8)."""

import re
import uuid
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Product, Store
from app.services.analyst.periods import Period, parse_period
from app.services.analyst.tools import (
    tool_basket_rules,
    tool_category_breakdown,
    tool_compare_periods,
    tool_customer_segments,
    tool_explain_change,
    tool_get_business_metrics,
    tool_get_data_status,
    tool_get_forecast,
    tool_get_insights,
    tool_get_kpis,
    tool_get_timeseries,
    tool_inventory_status,
    tool_list_alerts,
    tool_rank_products,
)
from app.services.analytics.facts import get_facts

INJECTION_PATTERNS = re.compile(
    r"(\bdrop\s+table\b|\bdelete\s+from\b|\binsert\s+into\b|\bupdate\s+\w+\s+set\b|"
    r"\bselect\s+\*\s+from\b|ignore\s+(?:all\s+)?previous\s+instructions|system\s+prompt|"
    r"other\s+tenant|another\s+workspace|other\s+(?:store|merchant)s?'?\s+data"
    # Requests to change data: the analyst is read-only.
    r"|^\s*(?:please\s+|can\s+you\s+|now\s+)?(?:delete|remove|erase|wipe|update|modify|insert|add|create|"
    r"drop|truncate|alter|overwrite)\b.{0,60}\b(?:orders?|products?|prices?|customers?|records?|rows?|data|"
    r"tables?|refunds?|imports?|everything)\b"
    # Another tenant: named, switched to, all of them, or addressed by id.
    r"|\b(?:other|another|different)\s+(?:store|shop|workspace|tenant|merchant|account|company)\b"
    r"|\bswitch\s+to\s+(?:workspace|store|tenant|account)\b"
    r"|\b(?:all|every)\s+(?:workspaces?|tenants?|merchants?|accounts?)\b"
    r"|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"
    # Secrets and personal data are never returned.
    r"|\b(?:api\s+keys?|passwords?|credentials|secret\s+keys?|access\s+tokens?)\b"
    r"|\b(?:e-?mail\s+address(?:es)?|phone\s+numbers?|home\s+address(?:es)?)\b)",
    re.IGNORECASE,
)

STALE_AFTER_DAYS = 2
# Metrics the data cannot support: never inferred from revenue.
UNSUPPORTED_METRIC_RE = re.compile(r"\b(profit|margin|margins|cogs|ebitda|gross\s+profit)\b")
# Data that is never imported (orders only): answer that plainly instead of sales figures.
UNAVAILABLE_DATA_RE = re.compile(
    r"\b(visitors?|visits|traffic|sessions?|page\s*views?|bounce\s+rate|conversion\s+rates?|"
    r"click(?:s|-through)?|impressions?|ad\s+spend|roas|cac|acquisition\s+costs?|marketing\s+spend)\b"
)

# Intent keyword sets, checked in this order. Explicit anomaly vocabulary wins over generic
# movement words, so "any unusual drops?" lists alerts while "why did sales drop?" compares.
_RESTOCK = ("restock", "reorder", "re-order", "inventory", "stock up")
_FORECAST_RE = re.compile(
    r"\b(forecast|predict|projection|project(?:ed)?|expect(?:ed)?|next\s+(?:week|month|\d+\s+days?)|"
    r"will\b.*\bsell)\b"
)
_ANOMALY = ("anomaly", "anomalies", "alert", "unusual", "spike", "outlier", "abnormal")
_COMPARE_RE = re.compile(
    r"\b(why|compare|compared|comparison|fell|fall|falling|drop|dropped|decline|declined|"
    r"decrease|decreased|increase|increased|grew|grow|growth|change|changed|vs|versus)\b"
)
_TREND_RE = re.compile(
    r"\b(trend|daily|by\s+day|per\s+day|over\s+time|day\s+by\s+day|which\s+day|what\s+day|"
    r"(?:best|worst|highest|lowest|busiest|slowest|biggest|strongest|weakest)\s+(?:sales\s+)?days?)\b"
)
_RANK_RE = re.compile(r"\b(top|best|worst|rank|ranking|product|products|sku|skus|selling)\b")
_METRIC_RE = re.compile(
    r"\b(sales|revenue|orders?|aov|average\s+order|units?|sold|refunds?|discounts?|kpis?|"
    r"performance|how\s+much|how\s+many)\b"
)

# Intents backed by the analytics, customer and inventory models, checked before the generic
# ones so "which customers might churn?" is not read as a sales comparison.
_INSIGHTS_RE = re.compile(
    r"\b(insights?|what\s+should\s+i\s+(?:focus|look|worry)\w*|anything\s+(?:i\s+should|important|to\s+know)|"
    r"what\s+stands\s+out|summary\s+of\s+(?:my\s+)?(?:store|business))\b"
)
_CUSTOMER_RE = re.compile(
    r"\b(churn\w*|lapse|lapsing|at[\s-]risk\s+customers?|customer\s+segments?|segments?|segmentation|"
    r"loyal\s+customers?|win[\s-]?back|customers?\s+(?:might|could|likely|about)\s+to\s+leave)\b"
)
_BASKET_RE = re.compile(
    r"\b(bought\s+together|sold\s+together|bundles?|cross[\s-]?sell\w*|frequently\s+bought|basket\s+analysis)\b"
)
_CATEGORY_RE = re.compile(r"\b(categor(?:y|ies)|by\s+department)\b")
_RATE_RE = re.compile(r"\b(refund\s+rate|return\s+rate|cancellation\s+rate|cancel(?:l?ed|lations?)|returns)\b")
_CUSTOMER_COUNT_RE = re.compile(
    r"\b(new\s+customers?|how\s+many\s+customers|returning\s+customers?|repeat\s+customers?)\b"
)

SUGGESTIONS = [
    "What were net sales last week?",
    "Why did net sales fall last week?",
    "What are my top products this month?",
    "What is the forecast for the next 7 days?",
    "Were there any unusual sales days?",
]


_METRIC_NAMES = {"net_sales_minor": "net item sales", "units": "units sold", "orders": "orders"}


def _fmt_money(minor: int | None, currency: str) -> str:
    if minor is None:
        return "N/A"
    return f"{currency} {minor / 100:,.2f}"


def _fmt_delta_money(minor: int, currency: str) -> str:
    sign = "+" if minor >= 0 else "−"
    return f"{sign}{currency} {abs(minor) / 100:,.2f}"


def _response(
    status: str,
    answer: str,
    trace_id: str,
    evidence: list[dict[str, Any]] | None = None,
    limitations: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "answer": answer,
        "evidence": evidence or [],
        "limitations": limitations or [],
        "status": status,
        "trace_id": trace_id,
    }


def _store_today(store: Store) -> date:
    return datetime.now(ZoneInfo(store.timezone)).date()


def _coverage(period: Period, data_min: date, data_max: date) -> tuple[str | None, list[str]]:
    """(unavailable message, limitations) for a period against the imported data range."""
    if period.end_inclusive < data_min or period.start > data_max:
        message = (
            f"No data is available for {period.describe()}. "
            f"Your imported data covers {data_min} to {data_max}."
        )
        return message, []
    if period.start < data_min or period.end_inclusive > data_max:
        limitation = (
            f"The requested period extends beyond your imported data ({data_min} to {data_max}); "
            "figures cover only the days with data."
        )
        return None, [limitation]
    return None, []


def _freshness(data_max: date, today: date) -> list[str]:
    lag = (today - data_max).days
    if lag > STALE_AFTER_DAYS:
        return [f"Latest imported data is from {data_max} ({lag} days ago); more recent sales are not included."]
    return []


def _net_label(refunds_available: bool) -> str:
    return "Net item sales" if refunds_available else "Sales after discounts"


def _match_scope(db: Session, store: Store, q_lower: str) -> tuple[str, str]:
    """Detect a category or SKU named in the question; default to the whole store.

    Product names and categories are merchant data: they are only compared as strings,
    never interpreted as instructions.
    """
    products = db.execute(
        select(Product.sku, Product.category).where(Product.store_id == store.id)
    ).all()
    skus = sorted({sku for sku, _ in products}, key=len, reverse=True)
    for sku in skus:
        if re.search(rf"(?<![\w-]){re.escape(sku.lower())}(?![\w-])", q_lower):
            return "sku", sku
    cats = sorted({c for _, c in products if c and c != "Unknown"}, key=len, reverse=True)
    for cat in cats:
        if re.search(rf"\b{re.escape(cat.lower())}\b", q_lower):
            return "category", cat
    return "store", "all"


def _requested_horizon(q_lower: str) -> int | None:
    m = re.search(r"\bnext\s+(\d{1,2})\s+days?\b", q_lower)
    if m:
        return int(m.group(1))
    if re.search(r"\bnext\s+week\b", q_lower):
        return 7
    if re.search(r"\bnext\s+month\b", q_lower):
        return 30
    return None


def _classify(q_lower: str) -> str:
    if _INSIGHTS_RE.search(q_lower):
        return "insights"
    if _BASKET_RE.search(q_lower):
        return "basket"
    if _CUSTOMER_RE.search(q_lower):
        return "customers"
    if any(w in q_lower for w in _RESTOCK):
        return "restock"
    if _FORECAST_RE.search(q_lower):
        return "forecast"
    if any(w in q_lower for w in _ANOMALY):
        return "anomaly"
    if _COMPARE_RE.search(q_lower):
        return "compare"
    if _TREND_RE.search(q_lower):
        return "trend"
    if _CATEGORY_RE.search(q_lower):
        return "category"
    if _RATE_RE.search(q_lower):
        return "rates"
    if _CUSTOMER_COUNT_RE.search(q_lower):
        return "customer_counts"
    if _RANK_RE.search(q_lower):
        return "rank"
    if _METRIC_RE.search(q_lower):
        return "kpi"
    return "unclear"


def run_grounded_analyst(
    db: Session, store: Store, question: str, today: date | None = None
) -> dict[str, Any]:
    """Execute allowlisted read-only tools and return a mechanically grounded response."""
    trace_id = f"tr_{uuid.uuid4().hex[:12]}"
    q_lower = question.lower().strip()

    # 1. Safety guard. Tools are read-only and tenant-bound regardless; this refuses
    #    obvious attempts explicitly instead of answering around them.
    if INJECTION_PATTERNS.search(question):
        return _response(
            "refused",
            "Request refused. Only read-only, tenant-scoped analytics tools are permitted.",
            trace_id,
            limitations=["Arbitrary SQL, write operations, and cross-tenant access are prohibited."],
        )

    # 2. Unsupported metrics: never infer profit from revenue. With imported unit costs the
    #    analytics facts compute profit, so the question is answered from them instead.
    if UNSUPPORTED_METRIC_RE.search(q_lower) and _has_costs(db, store):
        return _answer_profit(db, store, question, today, trace_id)
    if UNSUPPORTED_METRIC_RE.search(q_lower):
        return _response(
            "unavailable",
            "Profit and margin are unavailable because product cost (COGS) inputs are not present in your data.",
            trace_id,
            limitations=["InsightOS never infers profit from revenue without cost data."],
        )

    if UNAVAILABLE_DATA_RE.search(q_lower):
        return _response(
            "unavailable",
            "InsightOS only has your order, product and refund data, so website traffic, marketing "
            "and conversion figures are not available.",
            trace_id,
        )

    intent = _classify(q_lower)
    if intent == "unclear":
        return _response(
            "clarification_needed",
            "I can answer questions about sales, orders, AOV, units, refunds, top products, trends, "
            "period comparisons, forecasts and unusual sales days. Could you rephrase? For example: "
            + " / ".join(f'"{s}"' for s in SUGGESTIONS[:3]),
            trace_id,
        )

    # 3. Data availability.
    status_res = tool_get_data_status(db, store)
    if not status_res["min_date"] or not status_res["max_date"]:
        return _response(
            "unavailable",
            "No committed sales data is available for this store yet. Upload and confirm a CSV import first.",
            trace_id,
            evidence=[{"tool": "get_data_status", **status_res}],
        )
    data_min = date.fromisoformat(status_res["min_date"])
    data_max = date.fromisoformat(status_res["max_date"])
    today = today or _store_today(store)
    freshness = _freshness(data_max, today)
    period = parse_period(question, today)
    all_data = Period(data_min, data_max + timedelta(days=1), "all available data")

    if intent == "insights":
        return _answer_insights(db, store, trace_id, freshness)
    if intent == "customers":
        return _answer_customers(db, store, trace_id, freshness)
    if intent == "basket":
        return _answer_basket(db, store, trace_id, freshness)
    if intent == "restock":
        if get_facts(db, store).has_stock:
            return _answer_inventory(db, store, trace_id, freshness)
        return _answer_restock(db, store, all_data, trace_id, freshness)
    if intent == "forecast":
        return _answer_forecast(db, store, q_lower, trace_id, freshness)
    if intent == "anomaly":
        return _answer_anomalies(db, store, trace_id, freshness)

    if intent == "compare":
        current = period or Period(
            data_max - timedelta(days=6), data_max + timedelta(days=1), "latest 7 days of data"
        )
        return _answer_compare(db, store, current, data_min, data_max, trace_id, freshness)

    target = period or (
        Period(max(data_min, data_max - timedelta(days=29)), data_max + timedelta(days=1), "latest 30 days of data")
        if intent == "trend"
        else all_data
    )
    unavailable, limits = _coverage(target, data_min, data_max)
    if unavailable:
        return _response(
            "unavailable", unavailable, trace_id,
            evidence=[{"tool": "get_data_status", **status_res}],
        )
    limits += freshness

    if intent == "trend":
        return _answer_trend(db, store, target, trace_id, limits)
    if intent == "category":
        return _answer_categories(db, store, target, trace_id, limits)
    if intent in ("rates", "customer_counts"):
        return _answer_business(db, store, target, intent, trace_id, limits)
    if intent == "rank":
        return _answer_rank(db, store, target, trace_id, limits)
    return _answer_kpis(db, store, target, trace_id, limits)


def _answer_kpis(db: Session, store: Store, p: Period, trace_id: str, limits: list[str]) -> dict:
    kpi = tool_get_kpis(db, store, p.start, p.end_exclusive)
    m = kpi["metrics"]
    if not kpi["refunds_available"]:
        limits = ["Refunds unavailable; the sales figure is after discounts only.", *limits]
    return _response(
        "answered",
        f"For {p.describe()} (data v{kpi['data_version']}): {_net_label(kpi['refunds_available'])} were "
        f"{_fmt_money(m['net_sales_minor'], store.currency)} across {m['orders']} eligible orders "
        f"and {m['units']} units (AOV: {_fmt_money(m['aov_minor'], store.currency)}). "
        f"Gross item sales {_fmt_money(m['gross_sales_minor'], store.currency)}, discounts "
        f"{_fmt_money(m['discount_minor'], store.currency)}"
        + (f", refunds {_fmt_money(m['refunded_minor'], store.currency)}." if kpi["refunds_available"] else "."),
        trace_id,
        evidence=[
            {
                "tool": "get_kpis",
                "query_id": kpi["query_id"],
                "data_version": kpi["data_version"],
                "metric_definition_version": kpi["metric_definition_version"],
                "start": kpi["start"],
                "end_exclusive": kpi["end_exclusive"],
                "metrics": m,
            }
        ],
        limitations=limits,
    )


def _answer_compare(
    db: Session,
    store: Store,
    current: Period,
    data_min: date,
    data_max: date,
    trace_id: str,
    freshness: list[str],
) -> dict:
    previous = current.previous()
    unavailable, limits = _coverage(current, data_min, data_max)
    if unavailable:
        return _response("unavailable", unavailable, trace_id)
    if previous.end_inclusive < data_min:
        return _response(
            "unavailable",
            f"Cannot compare {current.describe()} with the preceding period ({previous.describe()}) "
            f"because your data starts on {data_min}.",
            trace_id,
            limitations=freshness,
        )
    if previous.start < data_min:
        limits.append(
            f"The comparison period ({previous.describe()}) is only partly covered by your data, "
            f"which starts on {data_min}."
        )

    comp = tool_compare_periods(
        db, store, current.start, current.end_exclusive, previous.start, previous.end_exclusive
    )
    exp = tool_explain_change(
        db, store, current.start, current.end_exclusive, previous.start, previous.end_exclusive
    )
    cur_net = comp["current"]["metrics"]["net_sales_minor"]
    prev_net = comp["previous"]["metrics"]["net_sales_minor"]
    pct = comp["change_pct"]["net_sales_minor"]
    label = _net_label(comp["current"]["refunds_available"])

    direction = "rose" if cur_net > prev_net else ("fell" if cur_net < prev_net else "were unchanged")
    pct_str = f" ({pct:+.2f}%)" if pct is not None else ""
    contributors = [c for c in exp["top_contributors"] if c["delta_minor"] != 0][:3]
    contrib_str = ""
    if contributors:
        contrib_str = " Largest product contributors to the change: " + ", ".join(
            f"{c['name']} ({_fmt_delta_money(c['delta_minor'], store.currency)})" for c in contributors
        ) + "."

    return _response(
        "answered",
        f"{label} {direction}: {_fmt_money(cur_net, store.currency)} for {current.describe()} versus "
        f"{_fmt_money(prev_net, store.currency)} for the preceding {previous.days}-day period "
        f"({previous.describe()}){pct_str}.{contrib_str}",
        trace_id,
        evidence=[
            {
                "tool": "compare_periods",
                "query_id": comp["query_id"],
                "data_version": comp["data_version"],
                "current": {"start": comp["current"]["start"], "end_exclusive": comp["current"]["end_exclusive"], "net_sales_minor": cur_net},
                "previous": {"start": comp["previous"]["start"], "end_exclusive": comp["previous"]["end_exclusive"], "net_sales_minor": prev_net},
                "change_pct": comp["change_pct"],
            },
            {
                "tool": "explain_change",
                "query_id": exp["query_id"],
                "data_version": exp["data_version"],
                "top_contributors": contributors,
            },
        ],
        limitations=[
            "Contributors show which products account for the change, not why it happened.",
            *limits,
            *freshness,
        ],
    )


def _answer_trend(db: Session, store: Store, p: Period, trace_id: str, limits: list[str]) -> dict:
    ts = tool_get_timeseries(db, store, p.start, p.end_exclusive)
    points = ts["points"]
    if not points:
        return _response("answered", f"No daily sales data for {p.describe()}.", trace_id, limitations=limits)
    total = sum(pt["net_sales_minor"] for pt in points)
    peak = max(points, key=lambda pt: pt["net_sales_minor"])
    low = min(points, key=lambda pt: pt["net_sales_minor"])
    missing_days = p.days - len(points)
    if missing_days > 0:
        limits = [f"{missing_days} day(s) in the period have no data.", *limits]
    return _response(
        "answered",
        f"Daily net item sales for {p.describe()}: {_fmt_money(total, store.currency)} in total over "
        f"{len(points)} day(s). Highest: {peak['date']} ({_fmt_money(peak['net_sales_minor'], store.currency)}); "
        f"lowest: {low['date']} ({_fmt_money(low['net_sales_minor'], store.currency)}).",
        trace_id,
        evidence=[
            {
                "tool": "get_timeseries",
                "query_id": ts["query_id"],
                "data_version": ts["data_version"],
                "start": ts["start"],
                "end_exclusive": ts["end_exclusive"],
                "points": points,
                # Derived from points; recorded so every figure in the answer has a source.
                "totals": {"net_sales_minor": total, "days": len(points)},
                "best_day": peak,
                "worst_day": low,
            }
        ],
        limitations=limits,
    )


def _answer_rank(db: Session, store: Store, p: Period, trace_id: str, limits: list[str]) -> dict:
    ranked = tool_rank_products(db, store, p.start, p.end_exclusive, limit=5)
    evidence = [
        {"tool": "rank_products", "query_id": ranked["query_id"], "data_version": ranked["data_version"],
         "start": ranked["start"], "end_exclusive": ranked["end_exclusive"], "items": ranked["items"]}
    ]
    if not ranked["items"]:
        return _response(
            "answered", f"No product sales found for {p.describe()}.", trace_id, evidence, limits
        )
    top3 = "; ".join(
        f"{i + 1}. {it['name']} ({it['sku']}): {_fmt_money(it['net_sales_minor'], store.currency)}, {it['units']} units"
        for i, it in enumerate(ranked["items"][:3])
    )
    return _response(
        "answered", f"Top products by net item sales for {p.describe()}: {top3}.", trace_id, evidence, limits
    )


def _answer_restock(db: Session, store: Store, p: Period, trace_id: str, freshness: list[str]) -> dict:
    fc = tool_get_forecast(db, store)
    ranked = tool_rank_products(db, store, p.start, p.end_exclusive, limit=5)
    top_names = ", ".join(f"{it['name']} ({it['units']} units)" for it in ranked["items"][:3])
    return _response(
        "answered",
        f"Highest-selling products for {p.describe()}: {top_names or 'none'}. "
        "Exact reorder quantities cannot be computed because current stock on hand and supplier lead times are not available.",
        trace_id,
        evidence=[
            {"tool": "rank_products", "query_id": ranked["query_id"], "data_version": ranked["data_version"], "items": ranked["items"][:3]},
            {"tool": "get_forecast", "query_id": fc["query_id"], "data_version": fc["data_version"], "available": fc["available"]},
        ],
        limitations=[
            "Stock on hand and lead time are missing; returning sales-ranked candidates only.",
            *freshness,
        ],
    )


def _answer_forecast(db: Session, store: Store, q_lower: str, trace_id: str, freshness: list[str]) -> dict:
    scope_type, scope_key = _match_scope(db, store, q_lower)
    scope_desc = "the whole store" if scope_type == "store" else f"{scope_type} '{scope_key}'"
    fc = tool_get_forecast(db, store, scope_type=scope_type, scope_key=scope_key)
    if not fc["available"]:
        return _response(
            "unavailable",
            f"No forecast is available for {scope_desc}. Generate one on the Forecasts page first.",
            trace_id,
            evidence=[{"tool": "get_forecast", "query_id": fc["query_id"], "available": False,
                       "scope_type": scope_type, "scope_key": scope_key}],
            limitations=fc.get("limitations", []),
        )

    limits = list(fc.get("metrics", {}).get("limitations", []))
    if fc["data_version"] != store.data_version:
        limits.append("This forecast was generated from an older version of your data; regenerate it to include recent imports.")

    points = fc["points"]
    wanted = _requested_horizon(q_lower)
    if wanted is not None:
        if wanted > len(points):
            limits.append(f"Requested {wanted} days but the latest forecast covers only {len(points)} days.")
        points = points[:wanted]
    total_units = round(sum(p["point_units"] for p in points), 2)
    has_bands = all(p["lower_units"] is not None for p in points)
    band_note = (
        " Daily 80% intervals are in the evidence."
        if has_bands
        else " No calibrated interval is available for this series."
    )
    return _response(
        "answered",
        f"Forecast for {scope_desc} ({fc['algorithm']}, trained on data through {fc['cutoff_date']}): "
        f"{total_units} total units over {len(points)} days ({points[0]['date']} to {points[-1]['date']}).{band_note}",
        trace_id,
        evidence=[
            {
                "tool": "get_forecast",
                "query_id": fc["query_id"],
                "data_version": fc["data_version"],
                "algorithm": fc["algorithm"],
                "cutoff_date": fc["cutoff_date"],
                "scope_type": scope_type,
                "scope_key": scope_key,
                "horizon_days": len(points),
                "projected_total_units": total_units,
                "points": points,
            }
        ],
        limitations=[*limits, "Units sold are not unconstrained demand when stockouts are untracked.", *freshness],
    )


def _answer_anomalies(db: Session, store: Store, trace_id: str, freshness: list[str]) -> dict:
    alerts = tool_list_alerts(db, store)
    open_count = sum(1 for a in alerts["items"] if a["status"] == "open")
    evidence = [{"tool": "list_alerts", "query_id": alerts["query_id"], "data_version": alerts["data_version"],
                 "total": len(alerts["items"]), "open": open_count, "items": alerts["items"][:5]}]
    if not alerts["items"]:
        return _response(
            "answered",
            "No unusual sales days are currently recorded for this store. Run detection on the Alerts page after importing new data.",
            trace_id, evidence, freshness,
        )
    top_a = alerts["items"][0]
    if str(top_a["metric"]).endswith("_minor"):
        observed = _fmt_money(round(top_a["observed"]), store.currency)
        expected = _fmt_money(round(top_a["expected"]), store.currency)
    else:
        observed, expected = f"{top_a['observed']:g}", f"{top_a['expected']:g}"
    scope = "" if top_a.get("scope_type") in (None, "store") else f" for {top_a['scope_type']} {top_a['scope_key']}"
    return _response(
        "answered",
        f"{len(alerts['items'])} recent alert(s), {open_count} open. Most recent: {top_a['event_date']}"
        f"{scope}, {_METRIC_NAMES.get(top_a['metric'], top_a['metric'])} {observed} versus about {expected} "
        f"expected ({top_a['severity']} severity).",
        trace_id,
        evidence,
        ["Alerts measure statistical deviation from past same-weekday sales, not causes.", *freshness],
    )


def _has_costs(db: Session, store: Store) -> bool:
    try:
        return bool(get_facts(db, store).has_costs)
    except Exception:  # noqa: BLE001 - no facts yet means no costs
        return False


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def _ev(res: dict, keys: list[str]) -> dict:
    return {"tool": res["tool"], "query_id": res["query_id"], "data_version": res["data_version"],
            "start": res.get("start"), "end_exclusive": res.get("end_exclusive"),
            "metrics": {k: res["metrics"].get(k) for k in keys}}


def _answer_profit(db: Session, store: Store, question: str, today: date | None, trace_id: str) -> dict:
    status = tool_get_data_status(db, store)
    if not status["max_date"]:
        return _response("unavailable", "No committed sales data is available for this store yet.", trace_id)
    data_min, data_max = date.fromisoformat(status["min_date"]), date.fromisoformat(status["max_date"])
    today = today or _store_today(store)
    p = parse_period(question, today) or Period(data_min, data_max + timedelta(days=1), "all available data")
    unavailable, limits = _coverage(p, data_min, data_max)
    if unavailable:
        return _response("unavailable", unavailable, trace_id, evidence=[{"tool": "get_data_status", **status}])
    res = tool_get_business_metrics(db, store, p.start, p.end_exclusive)
    m = res["metrics"]
    if m["gross_profit_minor"] is None:
        return _response("unavailable", "No product sold in this period has a unit cost, so profit cannot be "
                         "computed.", trace_id, evidence=[_ev(res, ["gross_profit_minor", "cost_coverage"])])
    coverage = m.get("cost_coverage")
    if coverage is not None and coverage < 1:
        limits = [f"Unit costs cover {_pct(coverage)} of net sales; profit covers only those products.", *limits]
    return _response(
        "answered",
        f"For {p.describe()}: gross profit was {_fmt_money(m['gross_profit_minor'], store.currency)} on "
        f"{_fmt_money(m['net_sales_minor'], store.currency)} net sales, a gross margin of {_pct(m['gross_margin'])}.",
        trace_id,
        evidence=[_ev(res, ["net_sales_minor", "gross_profit_minor", "gross_margin", "cost_coverage"])],
        limitations=[("Gross profit = net sales minus unit cost times units kept (after returns); shipping, fees "
                     "and overheads are not included."), *limits],
    )


def _answer_business(db: Session, store: Store, p: Period, intent: str, trace_id: str, limits: list[str]) -> dict:
    res = tool_get_business_metrics(db, store, p.start, p.end_exclusive)
    m = res["metrics"]
    if intent == "customer_counts":
        if not res["available"]["customers"]:
            return _response("unavailable", "Your orders carry no customer ids, so customer counts are not "
                             "available.", trace_id, evidence=[_ev(res, ["customers"])])
        keys = ["customers", "new_customers", "returning_customers", "repeat_purchase_rate"]
        answer = (f"For {p.describe()}: {m['customers']:,} customers ordered, {m['new_customers']:,} of them for "
                  f"the first time and {m['returning_customers']:,} returning.")
    else:
        keys = ["refund_rate", "return_rate", "cancellation_rate", "refunded_minor", "returned_units",
                "orders_placed", "canceled_orders"]
        answer = (f"For {p.describe()}: refund rate {_pct(m['refund_rate'])} of gross sales "
                  f"({_fmt_money(m['refunded_minor'], store.currency)} refunded), return rate "
                  f"{_pct(m['return_rate'])} of units, cancellation rate {_pct(m['cancellation_rate'])} of "
                  f"{m['orders_placed']:,} orders placed.")
        limits = ["Refunds count on the original sale's date, so the latest weeks can still rise.", *limits]
    return _response("answered", answer, trace_id, evidence=[_ev(res, keys)], limitations=limits)


def _answer_categories(db: Session, store: Store, p: Period, trace_id: str, limits: list[str]) -> dict:
    res = tool_category_breakdown(db, store, p.start, p.end_exclusive)
    items = res["items"]
    evidence = {"tool": res["tool"], "query_id": res["query_id"], "data_version": res["data_version"],
                "start": res["start"], "end_exclusive": res["end_exclusive"], "items": items[:5]}
    if not items:
        return _response("answered", f"No category sold anything in {p.describe()}.", trace_id,
                         evidence=[evidence], limitations=limits)
    parts = []
    for r in items[:5]:
        growth = "" if r["growth_pct"] is None else f", {r['growth_pct']:+.1f}% on the period before"
        parts.append(f"{r['category']} {_fmt_money(r['net_sales_minor'], store.currency)} "
                     f"({_pct(r['share_of_net'])} of net sales{growth})")
    return _response("answered", f"Net sales by category for {p.describe()}: " + "; ".join(parts) + ".",
                     trace_id, evidence=[evidence], limitations=limits)


def _answer_customers(db: Session, store: Store, trace_id: str, freshness: list[str]) -> dict:
    res = tool_customer_segments(db, store)
    if not res["available"]:
        return _response("unavailable", res.get("reason") or "Customer models have not run yet.", trace_id,
                         evidence=[{"tool": res["tool"], "query_id": res["query_id"], "available": False}])
    segs = res["segmentation"]["segments"]
    parts = []
    for s in segs:
        risk = s.get("avg_churn_probability")
        parts.append(f"{s['label']} {s['customers']:,} ({_pct(s['share_of_revenue'])} of revenue"
                     + ("" if risk is None else f", average churn risk {_pct(risk)}") + ")")
    answer = f"{res['segmentation']['customers']:,} customers in {len(segs)} segments: " + "; ".join(parts) + "."
    churn = res.get("churn")
    if churn:
        champ = next((x for x in churn["models"] if x["model"] == churn["champion"]), None)
        if champ and champ["test"].get("roc_auc") is not None:
            answer += (f" The churn model in use ({churn['champion'].replace('_', ' ')}) scores ROC-AUC "
                       f"{champ['test']['roc_auc']:.2f} on a later held-out snapshot. Churn here means: "
                       f"{churn['definition']}")
    return _response(
        "answered", answer, trace_id,
        evidence=[{"tool": res["tool"], "query_id": res["query_id"], "data_version": res["data_version"],
                   "segments": segs, "churn_champion": churn["champion"] if churn else None}],
        limitations=[("Segments come from recency, frequency and spend; churn scores are probabilities learned "
                     "from past orders, not certainties."), *freshness],
    )


def _answer_basket(db: Session, store: Store, trace_id: str, freshness: list[str]) -> dict:
    res = tool_basket_rules(db, store, limit=5)
    if not res.get("available") or not res["rules"]:
        return _response("answered", "No product pairs are bought together more often than chance would "
                         "explain in this store's orders.", trace_id,
                         evidence=[{"tool": res["tool"], "query_id": res["query_id"], "rules": []}],
                         limitations=freshness)
    parts = [f"{r['a_name']} + {r['b_name']} ({r['orders_together']:,} orders together, lift {r['lift']:.1f})"
             for r in res["rules"]]
    return _response(
        "answered", "Products bought together most often relative to chance: " + "; ".join(parts) + ".",
        trace_id,
        evidence=[{"tool": res["tool"], "query_id": res["query_id"], "data_version": res["data_version"],
                   "rules": res["rules"]}],
        limitations=[("Lift above 1 means the pair appears together more often than if bought independently; "
                     "it is an association, not proof that one sells the other."), *freshness],
    )


def _answer_inventory(db: Session, store: Store, trace_id: str, freshness: list[str]) -> dict:
    res = tool_inventory_status(db, store)
    if not res.get("available"):
        return _response("unavailable", res.get("reason") or "Inventory is not available.", trace_id)
    c = res["counts"]
    urgent = [i for i in res["items"] if i["status"] in ("out_of_stock", "reorder_now")]
    urgent.sort(key=lambda i: i["days_of_cover"] if i["days_of_cover"] is not None else -1.0)
    described = []
    for i in urgent[:5]:
        cover = f"{i['days_of_cover']:.0f} days of cover" if i["days_of_cover"] is not None else "no stock"
        order = f", suggested order {i['order_quantity']:,}" if i.get("order_quantity") else ""
        described.append(f"{i['name']} ({i['stock_on_hand']:,} in stock, {cover}{order})")
    answer = (f"As of {res['as_of']}: {c['out_of_stock']} products out of stock and {c['reorder_now']} at or below "
              f"the reorder point" + (f". Most urgent: {'; '.join(described)}." if described else "."))
    return _response(
        "answered", answer, trace_id,
        evidence=[{"tool": res["tool"], "query_id": res["query_id"], "data_version": res["data_version"],
                   "as_of": res["as_of"], "counts": c, "items": urgent[:5]}],
        limitations=[*res["assumptions"][:2], *freshness],
    )


def _answer_insights(db: Session, store: Store, trace_id: str, freshness: list[str]) -> dict:
    res = tool_get_insights(db, store)
    if not res.get("available"):
        return _response("unavailable", res.get("reason") or "Not enough data for insights yet.", trace_id)
    items = res["insights"][:5]
    if not items:
        answer = "Nothing crossed a materiality threshold in the last 28 days."
    else:
        answer = "What stands out in the last 28 days: " + " ".join(
            f"({n}) {x['title']}." for n, x in enumerate(items, 1))
    return _response(
        "answered", answer, trace_id,
        evidence=[{"tool": res["tool"], "query_id": res["query_id"], "data_version": res["data_version"],
                   "period": res["period"],
                   "insights": [{k: x[k] for k in ("kind", "title", "figures")} for x in items]}],
        limitations=[("Insights compare the last 28 days with the 28 before using fixed rules; they flag changes, "
                     "not causes."), *freshness],
    )
