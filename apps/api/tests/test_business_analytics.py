"""Business analytics (app.services.analytics): every figure checked two ways, against the
dashboard's own daily metrics and against an independent pure-Python calculation over the
generated rows (docs/metric-dictionary.md)."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.demo_data.generator import generate, write_csvs
from app.models import Base, Import, Product, Store, Workspace
from app.services.analytics import metrics as m
from app.services.analytics.facts import clear_cache, get_facts
from app.services.ingestion.committer import commit_staged_import
from app.services.ingestion.validator import validate_import_files
from app.services.metrics.queries import get_kpis
from tests.conftest import bearer

ELIGIBLE = {"paid", "fulfilled", "completed"}
IST = ZoneInfo("Asia/Kolkata")


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    """A small demo store (120 days) imported through the real CSV importer."""
    data = generate(seed=7, end=date(2026, 12, 27), days=120, customers=900, target_orders=4000)
    files = write_csvs(data, tmp_path_factory.mktemp("demo"))
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    event.listen(engine, "connect", lambda c, _r: c.execute("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(engine)
    db = Session(engine, autoflush=False)
    ws = Workspace(name="demo")
    db.add(ws)
    db.flush()
    store = Store(workspace_id=ws.id, name="Demo", currency="INR", timezone="Asia/Kolkata")
    db.add(store)
    db.flush()
    imp = Import(workspace_id=ws.id, store_id=store.id, storage_key="x", sha256="0" * 64,
                 status="processing", mapping={}, counts={})
    db.add(imp)
    db.commit()
    staged = validate_import_files(files, store_currency="INR")
    assert not staged.errors, staged.errors[:3]
    commit_staged_import(db, imp, store, staged)
    clear_cache()
    yield db, store, data
    db.close()


class Independent:
    """The metric dictionary, written out over the generator's rows (no app code)."""

    def __init__(self, data):
        self.orders = {o["external_order_id"]: o for o in data.orders}
        self.products = {p["sku"]: p for p in data.products}
        self.refund = defaultdict(int)
        self.returned = defaultdict(int)
        for r in data.refunds:
            self.refund[r["external_line_id"]] += r["amount_minor"]
            self.returned[r["external_line_id"]] += r["returned_quantity"]
        self.lines = data.lines

    def day(self, oid):
        return datetime.fromisoformat(self.orders[oid]["ordered_at"]).astimezone(IST).date()

    def totals(self, start, end, category=None, region=None):
        gross = disc = ref = units = cost = costed_net = 0
        orders, customers = set(), set()
        for ln in self.lines:
            o = self.orders[ln["external_order_id"]]
            p = self.products[ln["sku"]]
            if o["status"] not in ELIGIBLE or not (start <= self.day(o["external_order_id"]) < end):
                continue
            if category and p["category"] != category or region and o["region"] != region:
                continue
            g = ln["unit_price_minor"] * ln["quantity"]
            r = self.refund[ln["external_line_id"]]
            gross, disc, ref, units = gross + g, disc + ln["discount_minor"], ref + r, units + ln["quantity"]
            orders.add(o["external_order_id"])
            if o["external_customer_id"]:
                customers.add(o["external_customer_id"])
            if p["unit_cost_minor"] is not None:
                kept = ln["quantity"] - min(self.returned[ln["external_line_id"]], ln["quantity"])
                cost += p["unit_cost_minor"] * kept
                costed_net += g - ln["discount_minor"] - r
        placed = [o for o in self.orders.values()
                  if start <= self.day(o["external_order_id"]) < end and (not region or o["region"] == region)]
        canceled = sum(1 for o in placed if o["status"] == "canceled")
        return {"gross": gross, "discount": disc, "refunded": ref, "net": gross - disc - ref, "units": units,
                "orders": len(orders), "customers": len(customers), "profit": costed_net - cost,
                "canceled": canceled, "placed": len(placed)}

    def new_customers(self, start, end):
        first = {}
        for o in self.orders.values():
            c = o["external_customer_id"]
            if c and o["status"] in ELIGIBLE:
                d = self.day(o["external_order_id"])
                first[c] = min(first.get(c, d), d)
        active = {o["external_customer_id"] for o in self.orders.values()
                  if o["external_customer_id"] and o["status"] in ELIGIBLE
                  and start <= self.day(o["external_order_id"]) < end}
        return sum(1 for c in active if first[c] >= start)


PERIODS = [(date(2026, 12, 1), date(2026, 12, 28)), (date(2026, 9, 15), date(2026, 10, 15)),
           (date(2026, 12, 20), date(2026, 12, 21))]


@pytest.mark.parametrize("start,end", PERIODS)
def test_totals_match_dashboard_kpis_and_independent_calculation(demo, start, end):
    db, store, data = demo
    f = get_facts(db, store)
    truth = Independent(data).totals(start, end)
    got = m.totals(f, m.Scope(start, end))
    kpis = get_kpis(db, store, start, end)["metrics"]
    for key in ("gross_sales_minor", "discount_minor", "refunded_minor", "net_sales_minor", "orders", "units",
                "aov_minor"):
        assert got[key] == kpis[key], key  # same numbers as the dashboard, to the paisa
    assert (got["gross_sales_minor"], got["discount_minor"], got["refunded_minor"], got["net_sales_minor"],
            got["orders"], got["units"]) == (truth["gross"], truth["discount"], truth["refunded"], truth["net"],
                                             truth["orders"], truth["units"])
    assert got["customers"] == truth["customers"]
    assert got["canceled_orders"] == truth["canceled"]
    assert got["cancellation_rate"] == round(truth["canceled"] / truth["placed"], 4)
    assert got["gross_profit_minor"] == pytest.approx(truth["profit"], abs=1)


def test_category_and_region_filters(demo):
    db, store, data = demo
    f = get_facts(db, store)
    ind = Independent(data)
    start, end = PERIODS[0]
    category = f.categories[0]
    got = m.totals(f, m.Scope(start, end, category=category))
    assert got["net_sales_minor"] == ind.totals(start, end, category=category)["net"]
    assert got["net_sales_minor"] == get_kpis(db, store, start, end, category=category)["metrics"]["net_sales_minor"]
    region = f.regions[0]
    got = m.totals(f, m.Scope(start, end, region=region))
    truth = ind.totals(start, end, region=region)
    assert (got["net_sales_minor"], got["orders"], got["canceled_orders"]) == (truth["net"], truth["orders"],
                                                                                truth["canceled"])
    # Regions add up to the store (every generated order has a region).
    assert sum(r["net_sales_minor"] for r in m.region_table(f, m.Scope(start, end))) == \
        m.totals(f, m.Scope(start, end))["net_sales_minor"]


def test_new_customers_and_unknown_filters(demo):
    db, store, data = demo
    f = get_facts(db, store)
    start, end = PERIODS[0]
    assert m.totals(f, m.Scope(start, end))["new_customers"] == Independent(data).new_customers(start, end)
    empty = m.totals(f, m.Scope(start, end, category="No Such Category"))
    assert empty["net_sales_minor"] == 0 and empty["orders"] == 0
    assert empty["aov_minor"] is None and empty["refund_rate"] is None  # zero denominators are None, not 0


def test_series_adds_up_and_comparisons(demo):
    db, store, _ = demo
    f = get_facts(db, store)
    scope = m.Scope(date(2026, 10, 1), date(2026, 12, 28))
    total = m.totals(f, scope)["net_sales_minor"]
    for granularity in ("day", "week", "month"):
        pts = m.series(f, scope, granularity)
        assert sum(p["net_sales_minor"] for p in pts) == total
    assert len(m.series(f, scope, "day")) == (scope.end_exclusive - scope.start).days
    assert scope.shifted("previous") == m.Scope(date(2026, 7, 5), date(2026, 10, 1))
    assert scope.shifted("yoy").start == date(2025, 10, 1)
    assert m.change(150, 100) == {"previous": 100, "delta": 50, "pct": 50.0}
    assert m.change(5, 0)["pct"] is None


def test_product_table_sorting_paging_and_profit(demo):
    db, store, _ = demo
    f = get_facts(db, store)
    scope = m.Scope(date(2026, 11, 1), date(2026, 12, 28))
    full = m.product_table(f, scope, scope.shifted("previous"), limit=10_000)
    assert sum(r["net_sales_minor"] for r in full["items"]) == m.totals(f, scope)["net_sales_minor"]
    nets = [r["net_sales_minor"] for r in full["items"]]
    assert nets == sorted(nets, reverse=True)
    page2 = m.product_table(f, scope, None, limit=5, offset=5)
    assert [r["sku"] for r in page2["items"]] == [r["sku"] for r in full["items"][5:10]]
    by_units = m.product_table(f, scope, None, sort="units", descending=False, limit=10_000)["items"]
    assert [r["units"] for r in by_units] == sorted(r["units"] for r in by_units)
    no_cost = [r for r in full["items"] if r["gross_profit_minor"] is None]
    costs = {p.sku: p.unit_cost_minor for p in db.query(Product).all()}
    assert all(costs[r["sku"]] is None for r in no_cost)  # profit only where a cost exists


def test_cohorts_and_customer_value(demo):
    db, store, _ = demo
    f = get_facts(db, store)
    c = m.cohorts(f, date(2026, 12, 28))
    assert c["available"] and c["cohorts"]
    assert all(row["retention"][0] == 1.0 for row in c["cohorts"])  # month 0 is the first order
    v = m.customer_value(f, date(2026, 12, 28))
    assert v["customers"] == len({cust for cust in f.o_customer[f.o_eligible] if cust >= 0})


def test_analytics_api_sections_isolation_and_export(api, admin_sessions):
    owner = bearer("owner-1")
    ws = api.post("/api/v1/workspaces", json={"name": "A"}, headers=owner).json()["id"]
    store = api.post("/api/v1/stores", json={"workspace_id": ws, "name": "S", "currency": "INR",
                                             "timezone": "Asia/Kolkata"}, headers=owner).json()["id"]
    assert api.post(f"/api/v1/stores/{store}/demo-import", headers=owner).status_code == 201
    q = "start=2026-12-01&end=2026-12-03"
    for section in ("overview", "revenue", "customers", "products", "orders"):
        r = api.get(f"/api/v1/stores/{store}/analytics/{section}?{q}", headers=owner)
        assert r.status_code == 200, (section, r.text)
    ov = api.get(f"/api/v1/stores/{store}/analytics/overview?{q}", headers=owner).json()
    assert ov["metrics"]["net_sales_minor"] == 299000  # the mini store's documented total
    assert ov["metrics"]["gross_profit_minor"] is None and ov["available"]["costs"] is False
    assert any("unit_cost" in text for text in ov["limitations"])
    assert ov["metrics"]["cancellation_rate"] == 0.25  # 1 of 4 orders placed
    # Another account cannot read it.
    assert api.get(f"/api/v1/stores/{store}/analytics/overview?{q}", headers=bearer("intruder")).status_code == 404
    bad = api.get(f"/api/v1/stores/{store}/analytics/overview?start=2026-12-03&end=2026-12-01", headers=owner)
    assert bad.status_code == 400
    assert api.get(f"/api/v1/stores/{store}/analytics/nope?{q}", headers=owner).status_code == 422
    csv_resp = api.get(f"/api/v1/stores/{store}/analytics-exports/products?{q}", headers=owner)
    assert csv_resp.status_code == 200 and "SKU-A" in csv_resp.text
    assert "text/csv" in csv_resp.headers["content-type"]


def test_partial_columns_keep_existing_values(tmp_path):
    """A products.csv without cost columns must not wipe costs from an earlier import."""
    from app.services.ingestion.validator import validate_import_files as validate

    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "products.csv").write_text("sku,name,category,unit_cost,stock_on_hand\nX,Thing,C,10.50,7\n")
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "products.csv").write_text("sku,name,category\nX,Thing renamed,C\n")
    first = validate({"products": tmp_path / "a" / "products.csv"}, "INR")
    second = validate({"products": tmp_path / "b" / "products.csv"}, "INR")
    assert first.products[0]["unit_cost_minor"] == 1050 and first.products[0]["stock_on_hand"] == 7
    assert "unit_cost_minor" not in second.products[0]
    (tmp_path / "c").mkdir()
    (tmp_path / "c" / "products.csv").write_text("sku,name,unit_cost\nY,Bad,-3\n")
    bad = validate({"products": tmp_path / "c" / "products.csv"}, "INR")
    assert bad.errors and bad.errors[0].field == "unit_cost"

