"""Generate deterministic synthetic e-commerce CSV fixtures for InsightOS load testing.

Usage:
    python scripts/generate_demo.py --out data/raw/synthetic_10k --orders 10000
"""

import argparse
import csv
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

CATEGORIES = {
    "Drinkware": [("SKU-MUG-01", "Ceramic Mug", 499.00), ("SKU-TUM-01", "Insulated Tumbler", 899.00)],
    "Brewing": [("SKU-FP-01", "French Press", 1299.00), ("SKU-PO-01", "Pour Over Dripper", 749.00)],
    "Accessories": [("SKU-FLT-01", "Filter Pack (100)", 299.00), ("SKU-SCL-01", "Digital Scale", 1599.00)],
}


def generate(out_dir: Path, num_orders: int, days: int, seed: int) -> None:
    rng = random.Random(seed)
    out_dir.mkdir(parents=True, exist_ok=True)

    products = []
    for cat, items in CATEGORIES.items():
        for sku, name, price in items:
            products.append((sku, name, cat, price))

    with (out_dir / "products.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["sku", "name", "category"])
        for sku, name, cat, _ in products:
            w.writerow([sku, name, cat])

    start_dt = datetime(2026, 9, 1, 0, 0, tzinfo=timezone.utc)

    with (
        (out_dir / "orders.csv").open("w", newline="", encoding="utf-8") as fo,
        (out_dir / "order_items.csv").open("w", newline="", encoding="utf-8") as fi,
        (out_dir / "refunds.csv").open("w", newline="", encoding="utf-8") as fr,
    ):
        wo = csv.writer(fo)
        wi = csv.writer(fi)
        wr = csv.writer(fr)
        wo.writerow(["external_order_id", "ordered_at", "status", "currency", "external_customer_id"])
        wi.writerow(["external_order_id", "external_line_id", "sku", "quantity", "unit_price", "line_discount"])
        wr.writerow(["external_refund_id", "external_line_id", "external_order_id", "refunded_at", "amount", "returned_quantity"])

        refund_seq = 1
        for i in range(1, num_orders + 1):
            order_id = f"ORD-{i:06d}"
            day_offset = rng.randrange(days)
            sec_offset = rng.randrange(86400)
            ordered_at = start_dt + timedelta(days=day_offset, seconds=sec_offset)
            status = rng.choices(
                ["paid", "fulfilled", "completed", "canceled", "pending"],
                weights=[30, 30, 28, 7, 5],
                k=1,
            )[0]
            cust_id = f"CUST-{rng.randint(1, max(100, num_orders // 5)):05d}" if rng.random() > 0.1 else ""
            wo.writerow([order_id, ordered_at.isoformat(), status, "INR", cust_id])

            num_lines = rng.randint(1, 3)
            for ln in range(1, num_lines + 1):
                line_id = f"L-{i}-{ln}"
                sku, _, _, price = rng.choice(products)
                qty = rng.randint(1, 4)
                disc = round(price * qty * rng.choice([0.0, 0.0, 0.05, 0.10]), 2)
                wi.writerow([order_id, line_id, sku, qty, f"{price:.2f}", f"{disc:.2f}"])

                if status in ("paid", "fulfilled", "completed") and rng.random() < 0.04:
                    ref_amt = round(price, 2)
                    ref_at = ordered_at + timedelta(days=rng.randint(1, 5))
                    wr.writerow([f"REF-{refund_seq:06d}", line_id, order_id, ref_at.isoformat(), f"{ref_amt:.2f}", 1])
                    refund_seq += 1

    print(f"Generated {num_orders} orders in {out_dir}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="data/raw/synthetic_10k")
    parser.add_argument("--orders", type=int, default=10_000)
    parser.add_argument("--days", type=int, default=120)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    generate(Path(args.out), args.orders, args.days, args.seed)
