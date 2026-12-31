"""Analyst answers backed by the business analytics, customer and inventory models.

Every figure in an answer must equal what the matching analytics tool returns for the same
store, so these tests compare the answer text with the tool output computed independently.
"""

from __future__ import annotations

from datetime import date
from uuid import UUID

import pytest

from app.models import Store
from app.services import demo
from app.services.analyst.agent import _classify, _fmt_money, run_grounded_analyst
from app.services.analytics import metrics as m
from app.services.analytics.facts import get_facts
from app.services.intelligence import customer_segments, inventory
from tests.conftest import settings_for_tests

SMALL = {"days": 150, "target_orders": 3500, "customers": 700}
TODAY = date(2026, 12, 28)


@pytest.fixture()
def demo_store(admin_sessions):
    with admin_sessions() as db:
        out = demo.seed(db, settings_for_tests(), **SMALL)
    assert out["status"] == "created"
    return UUID(out["store_id"])


@pytest.mark.parametrize(
    ("question", "intent"),
    [
        ("Which customers are likely to churn?", "customers"),
        ("Show me my customer segments", "customers"),
        ("What products are frequently bought together?", "basket"),
        ("What should I restock?", "restock"),
        ("Any insights for me?", "insights"),
        ("What should I focus on this week?", "insights"),
        ("Sales by category last month", "category"),
        ("What was my refund rate last month?", "rates"),
        ("How many new customers did I get last week?", "customer_counts"),
        # Existing intents keep their meaning.
        ("Why did net sales fall last week?", "compare"),
        ("What are my top products this month?", "rank"),
        ("What were net sales last week?", "kpi"),
    ],
)
def test_classifier_routes_new_intents(question, intent):
    assert _classify(question.lower()) == intent


def test_profit_is_answered_from_imported_costs(admin_sessions, demo_store):
    with admin_sessions() as db:
        store = db.get(Store, demo_store)
        res = run_grounded_analyst(db, store, "What was my gross profit last month?", today=TODAY)
        assert res["status"] == "answered", res
        totals = m.totals(get_facts(db, store), m.Scope(date(2026, 11, 1), date(2026, 12, 1)))
        assert _fmt_money(totals["gross_profit_minor"], store.currency) in res["answer"]
        assert f"{totals['gross_margin'] * 100:.1f}%" in res["answer"]
        assert res["evidence"][0]["tool"] == "get_business_metrics"


def test_customer_segments_answer_matches_the_model(admin_sessions, demo_store):
    with admin_sessions() as db:
        store = db.get(Store, demo_store)
        res = run_grounded_analyst(db, store, "Show me my customer segments", today=TODAY)
        seg = customer_segments(db, store)
    assert res["status"] == "answered"
    assert f"{seg['segmentation']['customers']:,} customers" in res["answer"]
    for s in seg["segmentation"]["segments"]:
        assert f"{s['label']} {s['customers']:,}" in res["answer"]


def test_restock_uses_stock_levels_when_imported(admin_sessions, demo_store):
    with admin_sessions() as db:
        store = db.get(Store, demo_store)
        res = run_grounded_analyst(db, store, "What should I restock?", today=TODAY)
        inv = inventory(db, store)
    assert res["status"] == "answered"
    assert res["evidence"][0]["tool"] == "inventory_status"
    assert f"{inv['counts']['reorder_now']} at or below the reorder point" in res["answer"]


def test_insights_and_basket_answers_are_grounded(admin_sessions, demo_store):
    with admin_sessions() as db:
        store = db.get(Store, demo_store)
        ins = run_grounded_analyst(db, store, "Any insights for me?", today=TODAY)
        basket = run_grounded_analyst(db, store, "What products are frequently bought together?", today=TODAY)
    assert ins["status"] == "answered" and ins["evidence"][0]["tool"] == "get_insights"
    for item in ins["evidence"][0]["insights"]:
        assert item["title"] in ins["answer"]
    assert basket["status"] == "answered" and basket["evidence"][0]["tool"] == "basket_rules"
    for rule in basket["evidence"][0]["rules"]:
        assert f"{rule['a_name']} + {rule['b_name']}" in basket["answer"]


def test_rates_and_categories_match_analytics(admin_sessions, demo_store):
    with admin_sessions() as db:
        store = db.get(Store, demo_store)
        f = get_facts(db, store)
        scope = m.Scope(date(2026, 11, 1), date(2026, 12, 1))
        totals = m.totals(f, scope)
        rates = run_grounded_analyst(db, store, "What was my refund rate last month?", today=TODAY)
        cats = run_grounded_analyst(db, store, "Sales by category last month", today=TODAY)
        table = m.category_table(f, scope, scope.shifted("previous"))
    assert f"refund rate {totals['refund_rate'] * 100:.1f}%" in rates["answer"]
    assert f"cancellation rate {totals['cancellation_rate'] * 100:.1f}%" in rates["answer"]
    top = table[0]
    assert f"{top['category']} {_fmt_money(top['net_sales_minor'], store.currency)}" in cats["answer"]
