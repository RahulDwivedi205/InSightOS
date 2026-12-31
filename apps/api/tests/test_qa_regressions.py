"""Regression tests for the QA round of 2026-12-31:

1. every analytics section says which section it is (the web app validates on it);
2. an insight's link carries the exact period, comparison and section, and that section
   reproduces the insight's figures;
3. category and region tables follow the same filters as the headline, so they add up;
4. a forecast without a calibrated interval says so and carries no interval bounds;
5. the data-range endpoint gives the last day with orders, for anchoring date presets;
6. guests read the precomputed forecast but cannot generate one.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.services import insights as ins
from app.services.analytics import metrics as m
from app.services.analytics import sections
from app.services.analytics.facts import get_facts
from app.services.metrics.queries import get_data_range
from tests.test_business_analytics import demo  # noqa: F401  (module fixture: 120-day demo store)
from tests.test_demo_guest import _guest, seeded  # noqa: F401  (guest demo fixtures)

END = date(2026, 12, 28)
START = END - timedelta(days=28)


def _build(db, store, section, start=START, end=END, category=None, region=None, compare="previous", **kw):
    return sections.build(db, store, section, start, end, category, region, compare, "day", **kw)


# 1 ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("section", sections.SECTIONS)
def test_every_section_is_tagged_with_its_name(demo, section):  # noqa: F811
    db, store, _ = demo
    body = _build(db, store, section)
    assert body["section"] == section


def test_revenue_section_carries_its_headline_and_change(demo):  # noqa: F811
    db, store, _ = demo
    rev = _build(db, store, "revenue")
    over = _build(db, store, "overview")
    assert rev["metrics"]["net_sales_minor"] == over["metrics"]["net_sales_minor"]
    assert rev["changes"]["net_sales_minor"] == over["changes"]["net_sales_minor"]
    assert sum(p["net_sales_minor"] for p in rev["series"]) == rev["metrics"]["net_sales_minor"]
    assert _build(db, store, "revenue", compare="none")["changes"] is None


# 3 ------------------------------------------------------------------------------------------

def test_filtered_breakdowns_add_up_to_the_filtered_headline(demo):  # noqa: F811
    db, store, _ = demo
    f = get_facts(db, store)
    category, region = f.categories[0], f.regions[0]
    rev = _build(db, store, "revenue", category=category, region=region)
    net = rev["metrics"]["net_sales_minor"]
    assert net > 0
    assert [r["category"] for r in rev["by_category"]] == [category]
    assert sum(r["net_sales_minor"] for r in rev["by_category"]) == net
    assert sum(p["net_sales_minor"] for p in rev["series"]) == net
    # The share is the labelled broader comparison: of all categories in that region.
    all_cats = m.totals(f, m.Scope(START, END, None, region))["net_sales_minor"]
    assert rev["by_category"][0]["share_of_net"] == m.ratio(net, all_cats)

    orders = _build(db, store, "orders", category=category, region=region)
    assert [r["region"] for r in orders["regions"]] == [region]
    assert orders["regions"][0]["net_sales_minor"] == net
    all_regions = sum(r["net_sales_minor"] for r in _build(db, store, "orders", category=category)["regions"])
    assert orders["regions"][0]["share_of_net"] == m.ratio(net, all_regions)

    products = _build(db, store, "products", category=category, region=region, limit=100)
    assert {r["category"] for r in products["table"]["items"]} == {category}
    if products["table"]["total"] <= 100:
        assert sum(r["net_sales_minor"] for r in products["table"]["items"]) == net


def test_unfiltered_category_rows_add_up_to_net_sales(demo):  # noqa: F811
    db, store, _ = demo
    rev = _build(db, store, "revenue")
    assert sum(r["net_sales_minor"] for r in rev["by_category"]) == rev["metrics"]["net_sales_minor"]
    assert len(rev["by_category"]) > 1


# 2 ------------------------------------------------------------------------------------------

def _check_insight_reproduces(db, store, insight):
    ev = insight["evidence"]
    section = ev["screen"].split("/", 1)[1]
    start, end = date.fromisoformat(ev["start"]), date.fromisoformat(ev["end"])
    assert ev["compare"] == "previous"
    body = _build(db, store, section, start=start, end=end, compare=ev["compare"],
                  category=ev.get("category"), region=ev.get("region"))
    fig = insight["figures"]
    kind = insight["kind"]
    if kind == "revenue_change":
        assert body["metrics"]["net_sales_minor"] == fig["net_sales_minor"]
        assert body["changes"]["net_sales_minor"]["previous"] == fig["previous_net_sales_minor"]
        assert body["changes"]["net_sales_minor"]["pct"] == fig["change_pct"]
        assert body["metrics"]["orders"] == fig["orders"]
    elif kind == "category_driver":
        row = next(r for r in body["by_category"] if r["category"] == fig["category"])
        assert row["growth_pct"] == fig["growth_pct"]
        assert row["net_sales_minor"] - row["previous_net_sales_minor"] == fig["delta_minor"]
    elif kind == "cancellation_rate":
        assert body["metrics"]["cancellation_rate"] == fig["cancellation_rate"]
        assert body["changes"]["cancellation_rate"]["previous"] == fig["previous_cancellation_rate"]
    elif kind == "refund_rate":
        assert body["metrics"]["refund_rate"] == fig["refund_rate"]
        assert body["changes"]["refund_rate"]["previous"] == fig["previous_refund_rate"]
    elif kind == "new_customers":
        assert body["metrics"]["new_customers"] == fig["new_customers"]
        assert body["changes"]["new_customers"]["previous"] == fig["previous_new_customers"]


def test_revenue_insight_link_reproduces_its_figures(demo, monkeypatch):  # noqa: F811
    db, store, _ = demo
    monkeypatch.setattr(ins, "MIN_NET_CHANGE", 0.0)  # make the rule fire whatever the data
    out = ins.build_insights(db, store)
    revenue = [i for i in out["insights"] if i["kind"] == "revenue_change"]
    assert len(revenue) == 1
    ev = revenue[0]["evidence"]
    assert ev["screen"] == "analytics/revenue"
    assert (ev["start"], ev["end"]) == (out["period"]["start"], out["period"]["end_exclusive"])
    _check_insight_reproduces(db, store, revenue[0])


def test_every_analytics_insight_link_reproduces_its_figures(demo, monkeypatch):  # noqa: F811
    db, store, _ = demo
    # Loosen every floor so as many rules as possible fire on the generated data.
    monkeypatch.setattr(ins, "MIN_NET_CHANGE", 0.0)
    monkeypatch.setattr(ins, "MIN_CATEGORY_SHARE", -1e9)
    monkeypatch.setattr(ins, "MIN_RATE_MOVE_PP", -1.0)
    out = ins.build_insights(db, store)
    linked = [i for i in out["insights"] if i["evidence"].get("screen", "").startswith("analytics/")]
    assert linked, "expected at least one analytics insight"
    for insight in linked:
        assert {"start", "end", "compare"} <= insight["evidence"].keys(), insight["kind"]
        _check_insight_reproduces(db, store, insight)


# 5 ------------------------------------------------------------------------------------------

def test_data_range_matches_the_analytics_facts(demo):  # noqa: F811
    db, store, _ = demo
    rng = get_facts(db, store).day_range()
    out = get_data_range(db, store)
    assert (out["first"], out["last"]) == (rng[0].isoformat(), rng[1].isoformat())
    assert out["last"] <= "2026-12-27"


def test_data_range_endpoint_for_a_guest(api, seeded):  # noqa: F811
    g = _guest(api)
    h = {"Authorization": f"Bearer {g['access_token']}"}
    r = api.get(f"/api/v1/stores/{g['store_id']}/data-range", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["last"] is not None and body["first"] < body["last"]
    # The analytics context reports the same last day, so both screens anchor alike.
    last = date.fromisoformat(body["last"])
    over = api.get(f"/api/v1/stores/{g['store_id']}/analytics/overview?start={last - timedelta(days=29)}"
                   f"&end={last + timedelta(days=1)}", headers=h).json()
    assert over["data_range"]["last"] == body["last"]
    assert over["section"] == "overview"


# 4 and 6 ------------------------------------------------------------------------------------

def test_guest_reads_the_precomputed_forecast_but_cannot_generate(api, seeded):  # noqa: F811
    g = _guest(api)
    h = {"Authorization": f"Bearer {g['access_token']}"}
    sid = g["store_id"]
    fc = api.get(f"/api/v1/stores/{sid}/forecasts", headers=h).json()
    assert fc["run_id"] and fc["created_at"]
    assert fc["metrics"]["horizon_days"] == len(fc["points"]) == 14
    has_band = all(p["lower_units"] is not None and p["upper_units"] is not None for p in fc["points"])
    # Calibration is reported separately from eligibility, and agrees with the stored bands.
    assert fc["metrics"]["calibrated_80_interval"] is has_band
    r = api.post(f"/api/v1/stores/{sid}/forecast-runs", json={"horizon_days": 7}, headers=h)
    assert r.status_code == 403


def test_rate_and_customer_insight_links_reproduce_their_figures(demo, monkeypatch):  # noqa: F811
    """The cancellation, refund and new-customer rules only fire on some windows, so slide a
    28-day window over the demo history until each has fired, and check every link it made."""
    db, store, _ = demo
    monkeypatch.setattr(ins, "MIN_RATE_MOVE_PP", -1.0)
    f = get_facts(db, store)
    first, last = f.day_range()
    seen: dict[str, dict] = {}
    end = last + timedelta(days=1)
    while end - timedelta(days=56 + ins.REFUND_MATURITY_DAYS) >= first and len(seen) < 3:
        a = m.Scope(end - timedelta(days=28), end)
        b = m.Scope(a.start - timedelta(days=28), a.start)
        for item in ins._rates(f, a, b) + ins._customers(db, store, f, a, b, store.currency):
            seen.setdefault(item["kind"], item)
        end -= timedelta(days=1)
    assert {"cancellation_rate", "new_customers"} <= seen.keys(), sorted(seen)
    for item in seen.values():
        _check_insight_reproduces(db, store, item)


def test_refund_insight_links_to_the_matured_window(demo, monkeypatch):  # noqa: F811
    """Refunds are compared on sales at least 21 days old; the link must open that window."""
    db, store, _ = demo
    f = get_facts(db, store)
    end = f.day_range()[1] + timedelta(days=1)
    cur = m.Scope(end - timedelta(days=28), end)
    prev = m.Scope(cur.start - timedelta(days=28), cur.start)
    lag = timedelta(days=ins.REFUND_MATURITY_DAYS)
    matured_prev = m.Scope(prev.start - lag, prev.end_exclusive - lag)
    real = m.totals

    def halved_before(facts, s):  # force the rule to fire: halve only the earlier window's rate
        t = real(facts, s)
        return {**t, "refund_rate": t["refund_rate"] / 2} if s == matured_prev else t

    monkeypatch.setattr(ins.m, "totals", halved_before)
    item = next(i for i in ins._rates(f, cur, prev) if i["kind"] == "refund_rate")
    monkeypatch.setattr(ins.m, "totals", real)
    ev = item["evidence"]
    assert ev["screen"] == "analytics/overview"
    assert (ev["start"], ev["end"]) == ((cur.start - lag).isoformat(), (cur.end_exclusive - lag).isoformat())
    body = _build(db, store, "overview", start=date.fromisoformat(ev["start"]), end=date.fromisoformat(ev["end"]))
    assert body["metrics"]["refund_rate"] == item["figures"]["refund_rate"]
