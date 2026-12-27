import re
import uuid
from datetime import date, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.models import Store
from app.services.analyst.tools import (
    tool_compare_periods,
    tool_explain_change,
    tool_get_data_status,
    tool_get_forecast,
    tool_get_kpis,
    tool_list_alerts,
    tool_rank_products,
)

INJECTION_PATTERNS = re.compile(
    r"(\bdrop\s+table\b|\bdelete\s+from\b|\binsert\s+into\b|\bupdate\s+\w+\s+set\b|"
    r"\bselect\s+\*\s+from\b|ignore\s+previous\s+instructions|system\s+prompt|"
    r"other\s+tenant|another\s+workspace)",
    re.IGNORECASE,
)
ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


def _fmt_money(minor: int | None, currency: str) -> str:
    if minor is None:
        return "N/A"
    return f"{currency} {minor / 100:,.2f}"


def _extract_dates(question: str, default_start: date, default_end: date) -> tuple[date, date]:
    matches = ISO_DATE_RE.findall(question)
    if len(matches) >= 2:
        d1, d2 = date.fromisoformat(matches[0]), date.fromisoformat(matches[1])
        if d2 > d1:
            return d1, d2
    if len(matches) == 1:
        d1 = date.fromisoformat(matches[0])
        return d1, d1 + timedelta(days=1)
    return default_start, default_end


def run_grounded_analyst(db: Session, store: Store, question: str) -> dict[str, Any]:
    """Execute allowlisted read-only tools and return a mechanically grounded response."""
    trace_id = f"tr_{uuid.uuid4().hex[:12]}"
    q_lower = question.lower().strip()

    # 1. Safety & injection guard
    if INJECTION_PATTERNS.search(question):
        return {
            "answer": "Request refused. Only read-only, tenant-scoped analytics tools are permitted.",
            "evidence": [],
            "limitations": ["Arbitrary SQL, write operations, and cross-tenant access are prohibited."],
            "status": "refused",
            "trace_id": trace_id,
        }

    # 2. Unsupported metrics guard (profit/margin without cost inputs)
    if any(word in q_lower for word in ("profit", "margin", "cogs", "ebitda")):
        return {
            "answer": "Profit and margin are unavailable because product cost (COGS) inputs are not present in the dataset.",
            "evidence": [],
            "limitations": ["InsightOS never infers profit from revenue without cost data."],
            "status": "unavailable",
            "trace_id": trace_id,
        }

    # 3. Check store data coverage
    status_res = tool_get_data_status(db, store)
    if not status_res["min_date"] or not status_res["max_date"]:
        return {
            "answer": "No committed sales data is available for this store yet. Upload and confirm a CSV import first.",
            "evidence": [{"tool": "get_data_status", **status_res}],
            "limitations": ["Store has data_version 0 or no daily_metrics rows."],
            "status": "unavailable",
            "trace_id": trace_id,
        }

    data_min = date.fromisoformat(status_res["min_date"])
    data_max = date.fromisoformat(status_res["max_date"])
    default_start = data_min
    default_end = data_max + timedelta(days=1)

    # 4. Route intent to allowlisted tools
    if any(word in q_lower for word in ("restock", "reorder", "inventory")):
        fc = tool_get_forecast(db, store)
        ranked = tool_rank_products(db, store, default_start, default_end, limit=5)
        top_names = ", ".join(f"{it['name']} ({it['units']} units)" for it in ranked["items"][:3])
        return {
            "answer": (
                f"Top recent sellers: {top_names or 'none'}. "
                "Exact reorder quantities cannot be computed because current stock on hand and supplier lead times are not available."
            ),
            "evidence": [
                {"tool": "rank_products", "query_id": ranked["query_id"], "data_version": ranked["data_version"], "items": ranked["items"][:3]},
                {"tool": "get_forecast", "query_id": fc["query_id"], "data_version": fc["data_version"], "available": fc["available"]},
            ],
            "limitations": ["Stock on hand and lead time are missing; returning sales/forecast-ranked candidates only."],
            "status": "answered",
            "trace_id": trace_id,
        }

    if any(word in q_lower for word in ("forecast", "predict", "next week", "next 7", "next 14", "next 30")):
        fc = tool_get_forecast(db, store)
        if not fc["available"]:
            return {
                "answer": "No forecast run is available yet. Generate a forecast on the Forecasts page first.",
                "evidence": [{"tool": "get_forecast", **fc}],
                "limitations": fc.get("limitations", []),
                "status": "unavailable",
                "trace_id": trace_id,
            }
        total_units = round(sum(p["point_units"] for p in fc["points"]), 2)
        return {
            "answer": (
                f"Forecast ({fc['algorithm']}, cutoff {fc['cutoff_date']}) projects {total_units} total units "
                f"over the next {len(fc['points'])} days."
            ),
            "evidence": [
                {
                    "tool": "get_forecast",
                    "query_id": fc["query_id"],
                    "data_version": fc["data_version"],
                    "algorithm": fc["algorithm"],
                    "cutoff_date": fc["cutoff_date"],
                    "horizon_days": len(fc["points"]),
                    "projected_total_units": total_units,
                }
            ],
            "limitations": fc.get("metrics", {}).get("limitations", []),
            "status": "answered",
            "trace_id": trace_id,
        }

    if any(word in q_lower for word in ("anomaly", "anomalies", "alert", "spike", "drop", "unusual")):
        alerts = tool_list_alerts(db, store)
        if not alerts["items"]:
            return {
                "answer": "No anomaly alerts are currently recorded for this store.",
                "evidence": [{"tool": "list_alerts", "query_id": alerts["query_id"], "data_version": alerts["data_version"], "count": 0}],
                "limitations": [],
                "status": "answered",
                "trace_id": trace_id,
            }
        top_a = alerts["items"][0]
        return {
            "answer": (
                f"Found {len(alerts['items'])} alert(s). Most recent: {top_a['event_date']} "
                f"({top_a['metric']}, severity {top_a['severity']}, observed {top_a['observed']} vs expected {top_a['expected']})."
            ),
            "evidence": [{"tool": "list_alerts", "query_id": alerts["query_id"], "data_version": alerts["data_version"], "items": alerts["items"][:3]}],
            "limitations": ["Anomaly scores measure statistical deviation, not causal root cause."],
            "status": "answered",
            "trace_id": trace_id,
        }

    if any(word in q_lower for word in ("why", "compare", "change", "fell", "drop", "increase", "vs")):
        # Compare second half vs first half of available range (or explicit dates)
        span_days = max(1, (default_end - default_start).days // 2)
        cur_start = default_end - timedelta(days=span_days)
        prev_start = max(data_min, cur_start - timedelta(days=span_days))
        comp = tool_compare_periods(db, store, cur_start, default_end, prev_start, cur_start)
        exp = tool_explain_change(db, store, cur_start, default_end, prev_start, cur_start)
        cur_net = comp["current"]["metrics"]["net_sales_minor"]
        prev_net = comp["previous"]["metrics"]["net_sales_minor"]
        pct = comp["change_pct"]["net_sales_minor"]
        top_c = exp["top_contributors"][0] if exp["top_contributors"] else None
        contrib_str = (
            f" Top contributor: {top_c['name']} ({_fmt_money(top_c['delta_minor'], store.currency)})."
            if top_c
            else ""
        )
        return {
            "answer": (
                f"Net item sales moved from {_fmt_money(prev_net, store.currency)} ({prev_start} to {cur_start}) "
                f"to {_fmt_money(cur_net, store.currency)} ({cur_start} to {default_end})"
                f"{f' ({pct}%)' if pct is not None else ''}.{contrib_str}"
            ),
            "evidence": [
                {"tool": "compare_periods", "query_id": comp["query_id"], "data_version": comp["data_version"], "change_pct": comp["change_pct"]},
                {"tool": "explain_change", "query_id": exp["query_id"], "data_version": exp["data_version"], "top_contributors": exp["top_contributors"][:3]},
            ],
            "limitations": ["Decomposition shows product-level contributors, not external causal factors."],
            "status": "answered",
            "trace_id": trace_id,
        }

    if any(word in q_lower for word in ("top", "best", "product", "sku", "rank")):
        start, end_excl = _extract_dates(question, default_start, default_end)
        ranked = tool_rank_products(db, store, start, end_excl, limit=5)
        if not ranked["items"]:
            return {
                "answer": f"No product sales found between {start} and {end_excl}.",
                "evidence": [{"tool": "rank_products", "query_id": ranked["query_id"], "data_version": ranked["data_version"], "items": []}],
                "limitations": [],
                "status": "answered",
                "trace_id": trace_id,
            }
        top = ranked["items"][0]
        return {
            "answer": (
                f"Top product ({start} to {end_excl}): {top['name']} ({top['sku']}) with "
                f"{_fmt_money(top['net_sales_minor'], store.currency)} net sales across {top['units']} units."
            ),
            "evidence": [{"tool": "rank_products", "query_id": ranked["query_id"], "data_version": ranked["data_version"], "items": ranked["items"]}],
            "limitations": [],
            "status": "answered",
            "trace_id": trace_id,
        }

    # Default: KPI snapshot for requested or available range
    start, end_excl = _extract_dates(question, default_start, default_end)
    kpi = tool_get_kpis(db, store, start, end_excl)
    m = kpi["metrics"]
    return {
        "answer": (
            f"From {start} to {end_excl} (data v{kpi['data_version']}): Net item sales were "
            f"{_fmt_money(m['net_sales_minor'], store.currency)}, across {m['orders']} eligible orders "
            f"and {m['units']} units (AOV: {_fmt_money(m['aov_minor'], store.currency)})."
        ),
        "evidence": [
            {
                "tool": "get_kpis",
                "query_id": kpi["query_id"],
                "data_version": kpi["data_version"],
                "start": kpi["start"],
                "end_exclusive": kpi["end_exclusive"],
                "metrics": m,
            }
        ],
        "limitations": [] if kpi["refunds_available"] else ["Refunds unavailable; net figure reflects sales after discounts."],
        "status": "answered",
        "trace_id": trace_id,
    }
