import csv
import json
from collections import defaultdict
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import jwt
from fastapi.testclient import TestClient

from app.auth.supabase import verify_supabase_token
from app.core.config import Settings
from app.main import app

FIXTURE_DIR = Path(__file__).resolve().parents[3] / "data" / "fixtures" / "mini_store"
ELIGIBLE_STATUSES = {"paid", "fulfilled", "completed"}


def to_minor(value: str) -> int:
    return int((Decimal(value) * Decimal(100)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def test_health_endpoint():
    client = TestClient(app)
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["service"] == "insightos-api"
    assert body["request_id"].startswith("req_")


def test_supabase_jwt_verification():
    secret = "test-super-secret-jwt-key-32bytes"
    settings = Settings(supabase_jwt_secret=secret, supabase_jwt_audience="authenticated")
    token = jwt.encode(
        {"sub": "user-uuid-123", "email": "merchant@example.com", "aud": "authenticated"},
        secret,
        algorithm="HS256",
    )
    user = verify_supabase_token(token, settings)
    assert user.user_id == "user-uuid-123"
    assert user.email == "merchant@example.com"


def test_mini_store_fixture_reconciles_to_expected_metrics():
    expected = json.loads((FIXTURE_DIR / "expected_metrics.json").read_text())
    tz = ZoneInfo(expected["store_timezone"])

    with (FIXTURE_DIR / "orders.csv").open() as f:
        orders = {row["external_order_id"]: row for row in csv.DictReader(f)}

    with (FIXTURE_DIR / "order_items.csv").open() as f:
        items = list(csv.DictReader(f))

    with (FIXTURE_DIR / "refunds.csv").open() as f:
        refunds = list(csv.DictReader(f))

    by_date = defaultdict(
        lambda: {
            "gross_sales_minor": 0,
            "discount_minor": 0,
            "refunded_minor": 0,
            "units": 0,
            "returned_units": 0,
            "order_ids": set(),
        }
    )

    for item in items:
        order = orders[item["external_order_id"]]
        if order["status"] not in ELIGIBLE_STATUSES:
            continue
        sale_date = datetime.fromisoformat(order["ordered_at"]).astimezone(tz).date().isoformat()
        qty = int(item["quantity"])
        unit_price_minor = to_minor(item["unit_price"])
        discount_minor = to_minor(item["line_discount"])

        by_date[sale_date]["gross_sales_minor"] += unit_price_minor * qty
        by_date[sale_date]["discount_minor"] += discount_minor
        by_date[sale_date]["units"] += qty
        by_date[sale_date]["order_ids"].add(order["external_order_id"])

    for refund in refunds:
        order = orders[refund["external_order_id"]]
        if order["status"] not in ELIGIBLE_STATUSES:
            continue
        sale_date = datetime.fromisoformat(order["ordered_at"]).astimezone(tz).date().isoformat()
        by_date[sale_date]["refunded_minor"] += to_minor(refund["amount"])
        by_date[sale_date]["returned_units"] += int(refund["returned_quantity"] or 0)

    total_gross = 0
    total_discount = 0
    total_refunded = 0
    total_units = 0
    total_returned = 0
    total_orders = 0

    for date_key, exp_day in expected["by_date"].items():
        actual = by_date[date_key]
        net = actual["gross_sales_minor"] - actual["discount_minor"] - actual["refunded_minor"]
        order_count = len(actual["order_ids"])
        aov = int((Decimal(net) / Decimal(order_count)).quantize(Decimal(1), rounding=ROUND_HALF_UP))

        assert actual["gross_sales_minor"] == exp_day["gross_sales_minor"]
        assert actual["discount_minor"] == exp_day["discount_minor"]
        assert actual["refunded_minor"] == exp_day["refunded_minor"]
        assert net == exp_day["net_sales_minor"]
        assert order_count == exp_day["orders"]
        assert actual["units"] == exp_day["units"]
        assert actual["returned_units"] == exp_day["returned_units"]
        assert aov == exp_day["aov_minor"]

        total_gross += actual["gross_sales_minor"]
        total_discount += actual["discount_minor"]
        total_refunded += actual["refunded_minor"]
        total_units += actual["units"]
        total_returned += actual["returned_units"]
        total_orders += order_count

    total_net = total_gross - total_discount - total_refunded
    total_aov = int(
        (Decimal(total_net) / Decimal(total_orders)).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    )
    assert total_gross == expected["totals"]["gross_sales_minor"]
    assert total_discount == expected["totals"]["discount_minor"]
    assert total_refunded == expected["totals"]["refunded_minor"]
    assert total_net == expected["totals"]["net_sales_minor"]
    assert total_orders == expected["totals"]["orders"]
    assert total_units == expected["totals"]["units"]
    assert total_returned == expected["totals"]["returned_units"]
    assert total_aov == expected["totals"]["aov_minor"]
