"""Regression tests for: import rollback (FR-08), zero-filled scope series (FR-03/FR-04),
analyst period parsing and intent routing (FR-06)."""

from datetime import date, timedelta
from uuid import UUID

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.main import app
from app.models import Base, Customer, DailyMetric, Order, OrderItem, Product, Refund, Store
from app.services.analyst.agent import run_grounded_analyst
from app.services.analyst.periods import parse_period

TEST_JWT_SECRET = "test-super-secret-jwt-key-32bytes"
HEADERS = {
    "Authorization": "Bearer "
    + jwt.encode(
        {"sub": "owner-1", "email": "o@example.com", "aud": "authenticated"},
        TEST_JWT_SECRET,
        algorithm="HS256",
    )
}


@pytest.fixture()
def client(tmp_path):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    @event.listens_for(engine, "connect")
    def _fks(dbapi_connection, _record):
        cur = dbapi_connection.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: Settings(
        supabase_jwt_secret=TEST_JWT_SECRET,
        supabase_jwt_audience="authenticated",
        storage_local_root=str(tmp_path / "quarantine"),
    )
    with TestClient(app) as c:
        yield c, session_factory
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


def _store(c: TestClient) -> str:
    ws = c.post("/api/v1/workspaces", json={"name": "WS"}, headers=HEADERS).json()["id"]
    return c.post(
        "/api/v1/stores",
        json={"workspace_id": ws, "name": "S", "currency": "INR", "timezone": "Asia/Kolkata"},
        headers=HEADERS,
    ).json()["id"]


def _import(c: TestClient, store_id: str, files: dict[str, str]) -> str:
    imp = c.post(
        f"/api/v1/stores/{store_id}/imports",
        json={"files": [{"kind": k, "filename": f"{k}.csv"} for k in files]},
        headers=HEADERS,
    ).json()["id"]
    for kind, body in files.items():
        r = c.post(
            f"/api/v1/imports/{imp}/files/{kind}",
            files={"file": (f"{kind}.csv", body.encode(), "text/csv")},
            headers=HEADERS,
        )
        assert r.status_code == 200
    assert c.post(f"/api/v1/imports/{imp}/validate", headers=HEADERS).json()["status"] == "awaiting_confirmation"
    assert c.post(f"/api/v1/imports/{imp}/confirm", headers=HEADERS).json()["status"] == "succeeded"
    return imp


def _kpis(c: TestClient, store_id: str) -> dict:
    return c.get(
        f"/api/v1/stores/{store_id}/kpis?start=2026-12-01&end=2026-12-03", headers=HEADERS
    ).json()["metrics"]


IMPORT_A = {
    "products": "sku,name,category\nSKU-X,Mug v1,Drinkware\nSKU-Y,Press,Brewing\n",
    "orders": (
        "external_order_id,ordered_at,status,currency,external_customer_id\n"
        "O1,2026-12-01T12:00:00+05:30,paid,INR,CUST-1\n"
        "O2,2026-12-02T12:00:00+05:30,paid,INR,CUST-2\n"
    ),
    "order_items": (
        "external_order_id,external_line_id,sku,quantity,unit_price,line_discount\n"
        "O1,L1,SKU-X,2,100.00,0\n"
        "O2,L2,SKU-Y,1,300.00,0\n"
    ),
}
# B re-sends O1 with a changed line, adds O3 (SKU-Z has no product row: auto-created),
# renames SKU-X and refunds L2 (an order B does not itself contain).
IMPORT_B = {
    "products": "sku,name,category\nSKU-X,Mug v2,Drinkware\n",
    "orders": (
        "external_order_id,ordered_at,status,currency,external_customer_id\n"
        "O1,2026-12-01T12:00:00+05:30,paid,INR,CUST-1\n"
        "O3,2026-12-02T15:00:00+05:30,paid,INR,CUST-3\n"
    ),
    "order_items": (
        "external_order_id,external_line_id,sku,quantity,unit_price,line_discount\n"
        "O1,L1,SKU-X,5,100.00,0\n"
        "O3,L3,SKU-Z,1,50.00,0\n"
    ),
    "refunds": (
        "external_refund_id,external_line_id,external_order_id,refunded_at,amount,returned_quantity\n"
        "R1,L2,O2,2026-12-04T10:00:00+05:30,100.00,0\n"
    ),
}


def _count(db, model) -> int:
    return db.execute(select(func.count()).select_from(model)).scalar_one()


def test_delete_latest_import_restores_previous_versions(client):
    c, sf = client
    store_id = _store(c)
    _import(c, store_id, IMPORT_A)
    imp_b = _import(c, store_id, IMPORT_B)

    m = _kpis(c, store_id)
    assert (m["gross_sales_minor"], m["refunded_minor"], m["orders"]) == (85000, 10000, 3)

    resp = c.delete(f"/api/v1/imports/{imp_b}", headers=HEADERS)
    assert resp.status_code == 200
    version_after = resp.json()["data_version"]

    m = _kpis(c, store_id)
    assert (m["gross_sales_minor"], m["refunded_minor"], m["net_sales_minor"], m["orders"]) == (
        50000, 0, 50000, 2,
    )
    with sf() as db:
        assert db.execute(select(Product.name).where(Product.sku == "SKU-X")).scalar_one() == "Mug v1"
        assert db.execute(select(Product).where(Product.sku == "SKU-Z")).first() is None
        assert db.execute(select(Order).where(Order.external_order_id == "O3")).first() is None
        assert db.execute(select(OrderItem.quantity).where(OrderItem.external_line_id == "L1")).scalar_one() == 2
        assert _count(db, Refund) == 0
        assert {c_.external_customer_id for c_ in db.execute(select(Customer)).scalars()} == {"CUST-1", "CUST-2"}

    # Idempotent repeat: nothing changes.
    again = c.delete(f"/api/v1/imports/{imp_b}", headers=HEADERS)
    assert again.status_code == 200
    assert again.json()["data_version"] == version_after


def test_delete_earliest_import_keeps_later_import_data(client):
    c, sf = client
    store_id = _store(c)
    imp_a = _import(c, store_id, IMPORT_A)
    _import(c, store_id, IMPORT_B)

    assert c.delete(f"/api/v1/imports/{imp_a}", headers=HEADERS).status_code == 200

    # O1/L1 survive in B's version; O2 (only in A) goes, taking B's refund on L2 with it.
    m = _kpis(c, store_id)
    assert (m["gross_sales_minor"], m["refunded_minor"], m["orders"]) == (55000, 0, 2)
    with sf() as db:
        assert db.execute(select(Product.name).where(Product.sku == "SKU-X")).scalar_one() == "Mug v2"
        assert db.execute(select(Product).where(Product.sku == "SKU-Y")).first() is None
        assert db.execute(select(Product).where(Product.sku == "SKU-Z")).first() is not None
        assert {o.external_order_id for o in db.execute(select(Order)).scalars()} == {"O1", "O3"}
        assert {c_.external_customer_id for c_ in db.execute(select(Customer)).scalars()} == {"CUST-1", "CUST-3"}


def test_delete_all_imports_leaves_store_empty(client):
    c, sf = client
    store_id = _store(c)
    imp_a = _import(c, store_id, IMPORT_A)
    imp_b = _import(c, store_id, IMPORT_B)
    for imp in (imp_b, imp_a):
        assert c.delete(f"/api/v1/imports/{imp}", headers=HEADERS).status_code == 200

    assert _kpis(c, store_id)["orders"] == 0
    with sf() as db:
        for model in (Order, OrderItem, Refund, Product, Customer):
            assert _count(db, model) == 0, model.__name__


def _seed_metrics(sf, store_id: str, days: int, sku_every: int) -> date:
    """Store-scope rows every day; SKU/category rows only every `sku_every` days."""
    start = date(2026, 6, 1)
    with sf() as db:
        store = db.get(Store, UUID(store_id))
        store.data_version = 1
        for i in range(days):
            d = start + timedelta(days=i)
            db.add(DailyMetric(
                workspace_id=store.workspace_id, store_id=store.id, date=d, scope_type="store",
                scope_key="all", gross_minor=10000, units=10, order_count=5, data_version=1,
            ))
            if i % sku_every == 0:
                for scope_type, key in (("sku", "SKU-S"), ("category", "Slow")):
                    db.add(DailyMetric(
                        workspace_id=store.workspace_id, store_id=store.id, date=d,
                        scope_type=scope_type, scope_key=key, gross_minor=2000, units=2,
                        order_count=1, data_version=1,
                    ))
        db.commit()
    return start


def test_sku_forecast_counts_zero_sales_days(client):
    c, sf = client
    store_id = _store(c)
    _seed_metrics(sf, store_id, days=100, sku_every=4)

    body = c.post(
        f"/api/v1/stores/{store_id}/forecast-runs",
        json={"horizon_days": 7, "scope_type": "sku", "scope_key": "SKU-S"},
        headers=HEADERS,
    ).json()
    # Day 0 to day 99: 100 observations, 25 with sales. Before the fix only the 25 sale
    # days were counted and the series was wrongly judged sparse.
    assert body["metrics"]["observations"] == 100
    assert body["metrics"]["nonzero_days"] == 25
    assert body["metrics"]["eligible"] is True


def test_category_timeseries_shows_zero_days(client):
    c, sf = client
    store_id = _store(c)
    start = _seed_metrics(sf, store_id, days=8, sku_every=4)
    end = start + timedelta(days=8)
    pts = c.get(
        f"/api/v1/stores/{store_id}/timeseries?start={start}&end={end}&category=Slow",
        headers=HEADERS,
    ).json()["points"]
    assert len(pts) == 8
    assert [p["units"] for p in pts] == [2, 0, 0, 0, 2, 0, 0, 0]


TODAY = date(2026, 12, 9)  # a Wednesday


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("net sales from 2026-12-01 to 2026-12-07", (date(2026, 12, 1), date(2026, 12, 8))),
        ("What were net sales from December 1 to 7, 2026?", (date(2026, 12, 1), date(2026, 12, 8))),
        ("sales on Dec 3", (date(2026, 12, 3), date(2026, 12, 4))),
        ("sales Nov 28 - Dec 2", None),  # cross-month written range: handled below
        ("How did we do last week?", (date(2026, 11, 30), date(2026, 12, 7))),
        ("sales this week", (date(2026, 12, 7), date(2026, 12, 10))),
        ("sales yesterday", (date(2026, 12, 8), date(2026, 12, 9))),
        ("last 7 days", (date(2026, 12, 2), date(2026, 12, 9))),
        ("revenue last month", (date(2026, 11, 1), date(2026, 12, 1))),
        ("revenue in November", (date(2026, 11, 1), date(2026, 12, 1))),
        ("sales on Dec 25", (date(2025, 12, 25), date(2025, 12, 26))),  # future date → last year
        ("what were total sales", None),
    ],
)
def test_parse_period(question, expected):
    p = parse_period(question, TODAY)
    if question.startswith("sales Nov 28"):
        assert (p.start, p.end_exclusive) == (date(2026, 11, 28), date(2026, 12, 3))
    elif expected is None:
        assert p is None
    else:
        assert (p.start, p.end_exclusive) == expected


def _analyst_store(c, sf):
    store_id = _store(c)
    assert c.post(f"/api/v1/stores/{store_id}/demo-import", headers=HEADERS).status_code == 201
    db = sf()
    return db, db.get(Store, UUID(store_id)), store_id


def test_analyst_routing_and_periods(client):
    c, sf = client
    db, store, _ = _analyst_store(c, sf)  # mini_store data covers 2026-12-01 .. 2026-12-02
    try:
        # "drop" with "why" is a comparison, not an alert lookup.
        r = run_grounded_analyst(db, store, "Why did net sales drop yesterday?", today=date(2026, 12, 3))
        assert r["status"] == "answered"
        assert [e["tool"] for e in r["evidence"]] == ["compare_periods", "explain_change"]
        comp = r["evidence"][0]
        assert comp["current"]["net_sales_minor"] == 104000
        assert comp["previous"]["net_sales_minor"] == 195000
        assert comp["change_pct"]["net_sales_minor"] == -46.67
        assert "fell" in r["answer"]

        # Explicit anomaly vocabulary still lists alerts.
        r = run_grounded_analyst(db, store, "Were there any unusual drops?", today=date(2026, 12, 3))
        assert r["evidence"][0]["tool"] == "list_alerts"

        # PRD example phrasing, inclusive end date.
        r = run_grounded_analyst(
            db, store, "What were net sales from December 1 to 7, 2026?", today=date(2026, 12, 9)
        )
        assert r["status"] == "answered"
        assert r["evidence"][0]["metrics"]["net_sales_minor"] == 299000
        assert r["evidence"][0]["end_exclusive"] == "2026-12-08"
        assert any("beyond your imported data" in lim for lim in r["limitations"])

        # Comparison baseline before the data starts: say so instead of comparing to nothing.
        r = run_grounded_analyst(db, store, "Why did net sales fall last week?", today=date(2026, 12, 9))
        assert r["status"] == "unavailable"
        assert "starts on 2026-12-01" in r["answer"]

        # Period entirely outside the data.
        r = run_grounded_analyst(db, store, "What were sales in March 2026?", today=date(2026, 12, 9))
        assert r["status"] == "unavailable"

        # Stale data is disclosed.
        r = run_grounded_analyst(db, store, "What were net sales?", today=date(2026, 12, 27))
        assert r["status"] == "answered"
        assert any("days ago" in lim for lim in r["limitations"])

        # Off-topic: ask for clarification rather than dumping KPIs.
        r = run_grounded_analyst(db, store, "hello there", today=date(2026, 12, 3))
        assert r["status"] == "clarification_needed"
        assert r["evidence"] == []

        # Trend routes to the timeseries tool.
        r = run_grounded_analyst(db, store, "Show the daily sales trend", today=date(2026, 12, 3))
        assert r["evidence"][0]["tool"] == "get_timeseries"
    finally:
        db.close()


def test_analyst_forecast_scope(client):
    c, sf = client
    db, store, store_id = _analyst_store(c, sf)
    try:
        for scope_type, scope_key in (("store", "all"), ("category", "Drinkware"), ("sku", "SKU-B")):
            assert c.post(
                f"/api/v1/stores/{store_id}/forecast-runs",
                json={"horizon_days": 14, "scope_type": scope_type, "scope_key": scope_key},
                headers=HEADERS,
            ).status_code == 201
        db.expire_all()

        r = run_grounded_analyst(db, store, "What will Drinkware sell next week?", today=date(2026, 12, 3))
        ev = r["evidence"][0]
        assert (ev["scope_type"], ev["scope_key"], ev["horizon_days"]) == ("category", "Drinkware", 7)

        # A newer SKU run must not hide the store-level forecast.
        r = run_grounded_analyst(db, store, "What is the forecast?", today=date(2026, 12, 3))
        assert r["status"] == "answered"
        assert (r["evidence"][0]["scope_type"], r["evidence"][0]["horizon_days"]) == ("store", 14)

        r = run_grounded_analyst(db, store, "Forecast for Brewing", today=date(2026, 12, 3))
        assert r["status"] == "unavailable"
        assert "category 'Brewing'" in r["answer"]
    finally:
        db.close()
