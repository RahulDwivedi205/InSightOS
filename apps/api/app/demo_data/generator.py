"""Deterministic synthetic e-commerce store for the guest demo, the ML pipelines and their
evaluation. No merchant data: every row comes from a seeded generator.

Shape (defaults): 18 months of history, ~50,000 orders, ~100,000 order lines, 10,000 customers,
500 products in 10 categories, 10 Indian regions, INR, Asia/Kolkata.

What it models, so the analytics and models have something real to find:
  - demand: upward trend, weekday pattern, festive season (Diwali, year-end sale), a summer lull
  - customers: an acquisition curve; each customer has a purchase rate and a lifetime after
    which they stop buying (churn), so recency/frequency and churn labels are meaningful
  - baskets: 1-5 lines; 30 planted complementary product pairs (labeled) for basket analysis
  - promotions: dated campaigns that discount one category and lift its demand
  - cancellations (more on promotion days), pending orders in the last days, guest checkouts
  - returns: full and partial refunds, return rates that differ by category, and one labeled
    defective-batch product whose refunds jump for three weeks
  - inventory: unit cost for ~95% of products, stock on hand and supplier lead time, with some
    best sellers close to running out and some slow movers overstocked
  - labeled anomalies: an outage (drop), a viral day (spike), a cancellation spike, a refund
    spike, a category stockout window

The generator returns rows plus labels (GroundTruth); `write_csvs` writes the four import files
the CSV importer accepts. Bump GENERATOR_VERSION whenever the output changes.
"""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np

GENERATOR_VERSION = "demo-store-1.0.0"
DEFAULT_SEED = 20261231
IST = timezone(timedelta(hours=5, minutes=30))
CURRENCY = "INR"
TIMEZONE = "Asia/Kolkata"
STORE_NAME = "Kestrel Living (synthetic demo)"

REGIONS = [  # name, share of customers
    ("Maharashtra", 0.18), ("Karnataka", 0.14), ("Delhi NCR", 0.13), ("Tamil Nadu", 0.11),
    ("Telangana", 0.09), ("West Bengal", 0.08), ("Gujarat", 0.08), ("Uttar Pradesh", 0.08),
    ("Kerala", 0.06), ("Rajasthan", 0.05),
]

# name, price range (INR), return rate, nouns, adjectives
CATEGORIES: list[tuple[str, tuple[int, int], float, list[str], list[str]]] = [
    ("Kitchen & Dining", (299, 2999), 0.03,
     ["Serving Bowl", "Dinner Plate Set", "Chef Knife", "Spice Box", "Tea Kettle", "Cutting Board",
      "Steel Tiffin", "Mixing Bowl", "Coffee Mug", "Glass Tumbler Set"],
     ["Terracotta", "Brass", "Enamel", "Bamboo", "Copper"]),
    ("Home Decor", (399, 4999), 0.04,
     ["Wall Clock", "Table Lamp", "Cushion Cover", "Photo Frame", "Planter", "Wall Art Print",
      "Scented Candle", "Floor Rug", "Vase", "Mirror"],
     ["Handwoven", "Rustic", "Jaipur", "Minimal", "Kalamkari"]),
    ("Bedding & Bath", (599, 5999), 0.05,
     ["Bedsheet Set", "Quilt", "Bath Towel", "Pillow", "Blanket", "Bath Mat", "Duvet Cover",
      "Hand Towel Pair", "Mattress Topper", "Bathrobe"],
     ["Cotton", "Organic", "Percale", "Waffle", "Linen"]),
    ("Apparel", (399, 3499), 0.11,
     ["Kurta", "T-Shirt", "Linen Shirt", "Lounge Pants", "Dupatta", "Hoodie", "Denim Jacket",
      "Polo", "Saree", "Shorts"],
     ["Block-Print", "Khadi", "Indigo", "Classic", "Relaxed"]),
    ("Footwear", (899, 5999), 0.13,
     ["Running Shoe", "Kolhapuri Sandal", "Loafer", "Sneaker", "Slide", "Mojari", "Trail Shoe",
      "Canvas Shoe", "Flip-Flop", "Ankle Boot"],
     ["Lightweight", "Leather", "Everyday", "Cushioned", "Vegan"]),
    ("Electronics Accessories", (299, 3999), 0.06,
     ["Power Bank", "Wireless Earbuds", "USB-C Cable", "Phone Case", "Laptop Sleeve", "Charger",
      "Bluetooth Speaker", "Smartwatch Strap", "Keyboard", "Mouse"],
     ["Compact", "Fast", "Rugged", "Slim", "Pro"]),
    ("Beauty & Personal Care", (149, 1499), 0.02,
     ["Face Wash", "Hair Oil", "Lip Balm", "Sunscreen", "Body Lotion", "Shampoo Bar",
      "Beard Oil", "Face Serum", "Soap Trio", "Kajal"],
     ["Ayurvedic", "Herbal", "Rose", "Neem", "Sandalwood"]),
    ("Fitness", (299, 7999), 0.05,
     ["Yoga Mat", "Dumbbell Pair", "Resistance Band", "Skipping Rope", "Water Bottle", "Foam Roller",
      "Gym Bag", "Kettlebell", "Yoga Block", "Ab Wheel"],
     ["Grip", "Eco", "Studio", "Heavy-Duty", "Travel"]),
    ("Stationery", (79, 899), 0.02,
     ["Notebook", "Fountain Pen", "Planner", "Sketchbook", "Desk Organiser", "Gel Pen Set",
      "Sticky Notes", "Journal", "Pencil Case", "Calendar"],
     ["Handmade Paper", "Dotted", "A5", "Recycled", "Pocket"]),
    ("Toys & Games", (249, 2999), 0.04,
     ["Wooden Puzzle", "Board Game", "Card Game", "Building Blocks", "Soft Toy", "Kite",
      "Art Kit", "Spinning Top", "Chess Set", "Science Kit"],
     ["Classic", "Channapatna", "Family", "Mini", "Deluxe"]),
]

# Festive multipliers (month, day, days, lift): Diwali build-up and the year-end sale.
FESTIVALS = [
    (10, 20, 14, 1.55),  # Diwali season
    (12, 20, 10, 1.30),  # year-end sale
    (8, 15, 3, 1.20),    # Independence Day sale
]


@dataclass
class Labeled:
    date: str
    kind: str          # drop | spike | cancellation_spike | refund_spike | stockout
    metric: str        # net_sales_minor | units | orders | cancellation_rate | refund_rate
    scope_type: str    # store | category | sku
    scope_key: str
    factor: float
    days: int = 1
    note: str = ""


@dataclass
class GroundTruth:
    generator_version: str
    seed: int
    start: str
    end: str
    anomalies: list[Labeled] = field(default_factory=list)
    promotions: list[dict[str, Any]] = field(default_factory=list)
    bundle_pairs: list[tuple[str, str]] = field(default_factory=list)
    churn_horizon_days: int = 90

    def to_dict(self) -> dict[str, Any]:
        return {
            "generator_version": self.generator_version,
            "seed": self.seed,
            "start": self.start,
            "end": self.end,
            "anomalies": [a.__dict__ for a in self.anomalies],
            "promotions": self.promotions,
            "bundle_pairs": [list(p) for p in self.bundle_pairs],
            "churn_horizon_days": self.churn_horizon_days,
        }


@dataclass
class DemoStore:
    products: list[dict[str, Any]]
    orders: list[dict[str, Any]]
    lines: list[dict[str, Any]]
    refunds: list[dict[str, Any]]
    truth: GroundTruth


def _daterange(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def _festive_lift(d: date) -> float:
    lift = 1.0
    for month, day, days, factor in FESTIVALS:
        try:
            begin = date(d.year, month, day)
        except ValueError:
            continue
        offset = (d - begin).days
        if 0 <= offset < days:
            # Ramp up to the peak and fall away: a festival is not a flat block.
            shape = math.sin(math.pi * (offset + 0.5) / days)
            lift = max(lift, 1 + (factor - 1) * (0.5 + 0.5 * shape))
    return lift


def _products(rng: np.random.Generator) -> list[dict[str, Any]]:
    products = []
    for c_idx, (category, (lo, hi), _, nouns, adjectives) in enumerate(CATEGORIES):
        for n_idx, noun in enumerate(nouns):
            for a_idx, adjective in enumerate(adjectives):
                price = int(round(math.exp(rng.uniform(math.log(lo), math.log(hi))) / 10) * 10 - 1)
                margin = rng.uniform(0.30, 0.65)
                has_cost = rng.random() > 0.05
                products.append({
                    "sku": f"KL-{c_idx:02d}{n_idx:02d}{a_idx}",
                    "name": f"{adjective} {noun}",
                    "category": category,
                    "price_minor": price * 100,
                    "unit_cost_minor": int(price * 100 * (1 - margin)) if has_cost else None,
                    "popularity": float(rng.pareto(1.6) + 0.15),
                    "return_rate": CATEGORIES[c_idx][2] * rng.uniform(0.6, 1.4),
                    "lead_time_days": int(rng.choice([3, 5, 7, 10, 14, 21, 30])),
                    "launch_offset": 0,
                    "fade": 1.0,
                })
    # A tenth of the range launched part-way through; a few fade out (underperformers).
    for p in rng.choice(len(products), size=50, replace=False):
        products[p]["launch_offset"] = int(rng.integers(120, 420))
    for p in rng.choice(len(products), size=25, replace=False):
        products[p]["fade"] = float(rng.uniform(0.15, 0.5))
    return products


def generate(
    seed: int = DEFAULT_SEED,
    end: date = date(2026, 12, 27),
    days: int = 548,
    customers: int = 10_000,
    target_orders: int = 47_500,
) -> DemoStore:
    rng = np.random.default_rng(seed)
    start = end - timedelta(days=days - 1)
    dates = _daterange(start, end)
    n_days = len(dates)
    products = _products(rng)
    n_products = len(products)
    category_of = np.array([CATEGORIES.index(next(c for c in CATEGORIES if c[0] == p["category"])) for p in products])
    truth = GroundTruth(GENERATOR_VERSION, seed, start.isoformat(), end.isoformat())

    # ---- demand curve (orders per day before noise)
    t = np.arange(n_days)
    trend = 1.0 + 0.35 * t / n_days
    weekday = np.array([[1.0, 0.95, 0.93, 0.97, 1.05, 1.22, 1.18][d.weekday()] for d in dates])
    season = np.array([_festive_lift(d) * (0.88 if d.month in (6, 7) else 1.0) for d in dates])
    curve = trend * weekday * season

    # Promotions: a category discounted for 3-5 days, roughly every five weeks.
    promo_cat = np.full(n_days, -1)
    promo_pct = np.zeros(n_days)
    d0 = 20
    while d0 < n_days - 10:
        length = int(rng.integers(3, 6))
        cat = int(rng.integers(len(CATEGORIES)))
        pct = float(rng.choice([0.10, 0.15, 0.20, 0.25]))
        promo_cat[d0:d0 + length] = cat
        promo_pct[d0:d0 + length] = pct
        curve[d0:d0 + length] *= 1.12
        truth.promotions.append({"start": dates[d0].isoformat(), "days": length,
                                 "category": CATEGORIES[cat][0], "discount_pct": pct})
        d0 += int(rng.integers(28, 45))

    # Labeled store-level anomalies, kept away from promotions and festivals so the label is
    # the only thing unusual about the day.
    def quiet_day(lo: int, hi: int) -> int:
        lo, hi = max(1, min(lo, n_days - 2)), max(2, min(hi, n_days - 1))
        if hi <= lo:
            lo, hi = max(1, hi - 1), hi
        for _ in range(200):
            i = int(rng.integers(lo, hi))
            if promo_cat[max(0, i - 2):i + 3].max() < 0 and abs(season[i] - 1.0) < 0.01:
                return i
        return lo  # short histories: take the window's first day

    outage = quiet_day(int(n_days * 0.55), int(n_days * 0.65))
    viral = quiet_day(int(n_days * 0.70), int(n_days * 0.80))
    recent_drop = quiet_day(n_days - 30, n_days - 8)
    curve[outage] *= 0.30
    curve[viral] *= 2.6
    curve[recent_drop] *= 0.45
    truth.anomalies += [
        Labeled(dates[outage].isoformat(), "drop", "net_sales_minor", "store", "all", 0.30,
                note="Checkout outage: most of the day's orders never happened."),
        Labeled(dates[viral].isoformat(), "spike", "net_sales_minor", "store", "all", 2.6,
                note="A social post went viral."),
        Labeled(dates[recent_drop].isoformat(), "drop", "net_sales_minor", "store", "all", 0.45,
                note="Payment provider degraded for most of the day."),
    ]
    cancel_spike = quiet_day(int(n_days * 0.85), max(int(n_days * 0.85) + 1, n_days - 35))
    truth.anomalies.append(Labeled(dates[cancel_spike].isoformat(), "cancellation_spike", "cancellation_rate",
                                   "store", "all", 5.0, note="A courier strike: many orders cancelled."))

    daily_orders = rng.poisson(curve / curve.sum() * target_orders)

    # ---- customers: acquisition day, region, purchase rate, lifetime
    acq_weight = trend * season * weekday
    acq_day = np.sort(rng.choice(n_days, size=customers, p=acq_weight / acq_weight.sum()))
    region_names = [r[0] for r in REGIONS]
    region_p = np.array([r[1] for r in REGIONS])
    cust_region = rng.choice(len(REGIONS), size=customers, p=region_p / region_p.sum())
    kind = rng.choice(3, size=customers, p=[0.18, 0.42, 0.40])  # loyal, regular, occasional
    rate = np.where(kind == 0, rng.gamma(4.0, 0.012, customers),
                    np.where(kind == 1, rng.gamma(2.0, 0.006, customers), rng.gamma(1.2, 0.002, customers)))
    lifetime = np.where(kind == 0, rng.exponential(900, customers),
                        np.where(kind == 1, rng.exponential(300, customers), rng.exponential(90, customers)))
    churn_day = acq_day + lifetime.astype(int) + 1

    # ---- stockout window for one popular product (no sales for 12 days, labeled)
    popularity = np.array([p["popularity"] for p in products])
    stockout_sku = int(np.argsort(-popularity)[3])
    stockout_start = int(n_days * 0.6) + 5
    truth.anomalies.append(Labeled(dates[stockout_start].isoformat(), "stockout", "units", "sku",
                                   products[stockout_sku]["sku"], 0.0, days=12,
                                   note="Supplier delay: out of stock, so no sales."))
    # Defective batch: one product's refunds jump for 21 days.
    defect_sku = int(np.argsort(-popularity)[7])
    defect_start = int(n_days * 0.9)
    truth.anomalies.append(Labeled(dates[defect_start].isoformat(), "refund_spike", "refund_rate", "sku",
                                   products[defect_sku]["sku"], 6.0, days=21,
                                   note="A defective batch: most units of it were returned."))

    # ---- planted bundles: 30 complementary pairs, same or neighbouring category
    bundle_of: dict[int, int] = {}
    order_by_pop = list(np.argsort(-popularity)[:120])
    while len(truth.bundle_pairs) < 30:
        a = int(rng.choice(order_by_pop))
        same_cat = [i for i in range(n_products) if category_of[i] == category_of[a] and i != a]
        b = int(rng.choice(same_cat))
        if a in bundle_of or b in bundle_of:
            continue
        bundle_of[a], bundle_of[b] = b, a
        truth.bundle_pairs.append((products[a]["sku"], products[b]["sku"]))

    # ---- orders
    orders: list[dict[str, Any]] = []
    lines: list[dict[str, Any]] = []
    refunds: list[dict[str, Any]] = []
    first_order_done = np.zeros(customers, dtype=bool)
    by_acq: dict[int, list[int]] = {}
    for c, d in enumerate(acq_day):
        by_acq.setdefault(int(d), []).append(c)
    launch = np.array([p["launch_offset"] for p in products])
    fade = np.array([p["fade"] for p in products])
    order_seq = 0
    line_seq = 0
    refund_seq = 0
    for i, d in enumerate(dates):
        new_customers = by_acq.get(i, [])
        active = np.flatnonzero((acq_day < i) & (churn_day > i))
        n_repeat = max(0, int(daily_orders[i]) - len(new_customers))
        chosen: list[int] = list(new_customers)
        if n_repeat and active.size:
            w = rate[active]
            chosen += list(rng.choice(active, size=min(n_repeat, active.size), replace=False, p=w / w.sum()))
        n_guest = rng.binomial(max(1, len(chosen)), 0.05)
        buyers: list[int | None] = chosen + [None] * int(n_guest)

        # Product weights today: popularity, launch, fade, promotion lift, stockout.
        pw = popularity.copy()
        pw[launch > i] = 0.0
        faded = fade < 1.0
        pw[faded] *= np.where(i > n_days * 0.5, fade[faded], 1.0)
        if promo_cat[i] >= 0:
            pw[category_of == promo_cat[i]] *= 2.2
        if stockout_start <= i < stockout_start + 12:
            pw[stockout_sku] = 0.0
        pw /= pw.sum()

        days_from_end = n_days - 1 - i
        for buyer in buyers:
            order_seq += 1
            oid = f"KL{order_seq:07d}"
            # 08:00-23:30 store time
            ts = datetime.combine(d, time(int(rng.integers(8, 23)), int(rng.integers(0, 60))), IST)
            p_cancel = 0.035 + (0.025 if promo_cat[i] >= 0 else 0.0) + (0.22 if i == cancel_spike else 0.0)
            u = rng.random()
            if u < p_cancel:
                status = "canceled"
            elif days_from_end <= 2 and u < p_cancel + 0.15:
                status = "pending"
            elif days_from_end <= 5:
                status = "paid"
            else:
                status = "completed" if rng.random() < 0.8 else "fulfilled"
            region = region_names[cust_region[buyer]] if buyer is not None else region_names[
                int(rng.choice(len(REGIONS), p=region_p / region_p.sum()))]
            orders.append({
                "external_order_id": oid,
                "ordered_at": ts.isoformat(),
                "status": status,
                "currency": CURRENCY,
                "external_customer_id": f"CUST-{buyer + 1:05d}" if buyer is not None else "",
                "region": region,
            })
            if buyer is not None:
                first_order_done[buyer] = True

            n_lines = int(rng.choice([1, 1, 1, 1, 2, 2, 2, 3, 3, 4]))
            picked = list(dict.fromkeys(rng.choice(n_products, size=n_lines, p=pw)))
            for p_idx in list(picked):
                mate = bundle_of.get(int(p_idx))
                if mate is not None and mate not in picked and pw[mate] > 0 and rng.random() < 0.45:
                    picked.append(mate)
            coupon = 0.0 if rng.random() > 0.08 else float(rng.choice([0.05, 0.10]))
            for ln, p_idx in enumerate(picked, start=1):
                p = products[int(p_idx)]
                line_seq += 1
                qty = int(rng.choice([1, 1, 1, 1, 2, 2, 3]))
                pct = promo_pct[i] if promo_cat[i] == category_of[int(p_idx)] else coupon
                gross = p["price_minor"] * qty
                discount = round(gross * pct)
                lid = f"{oid}-{ln}"
                lines.append({"external_order_id": oid, "external_line_id": lid, "sku": p["sku"],
                              "quantity": qty, "unit_price_minor": p["price_minor"], "discount_minor": discount})
                if status not in ("paid", "fulfilled", "completed"):
                    continue
                r_rate = p["return_rate"]
                if int(p_idx) == defect_sku and defect_start <= i < defect_start + 21:
                    r_rate = min(0.8, r_rate * 6)
                if rng.random() < r_rate:
                    refund_seq += 1
                    net_line = gross - discount
                    kind_r = rng.random()
                    if kind_r < 0.6 or qty == 1:  # full return
                        amount, returned = net_line, qty
                    elif kind_r < 0.85:  # one unit back
                        amount, returned = net_line // qty, 1
                    else:  # goodwill partial refund, nothing returned
                        amount, returned = int(net_line * rng.uniform(0.15, 0.4)), 0
                    ref_at = ts + timedelta(days=int(rng.integers(3, 21)), hours=int(rng.integers(0, 8)))
                    refunds.append({"external_refund_id": f"RF{refund_seq:07d}", "external_line_id": lid,
                                    "external_order_id": oid, "refunded_at": ref_at.isoformat(),
                                    "amount_minor": amount, "returned_quantity": returned})

    # ---- stock on hand: days of cover drawn per product from its recent sales rate; a few best
    # sellers nearly out, a few slow movers overstocked.
    recent_units = np.zeros(n_products)
    sku_index = {p["sku"]: i for i, p in enumerate(products)}
    recent_cut = (end - timedelta(days=27)).isoformat()
    order_day = {o["external_order_id"]: o["ordered_at"][:10] for o in orders if o["status"] != "canceled"}
    for ln in lines:
        day = order_day.get(ln["external_order_id"])
        if day and day >= recent_cut:
            recent_units[sku_index[ln["sku"]]] += ln["quantity"]
    rate_per_day = recent_units / 28
    top = set(np.argsort(-rate_per_day)[:12][::2].tolist())
    slow = set(np.argsort(rate_per_day)[:40][::3].tolist())
    for i, p in enumerate(products):
        if i in top:
            cover = rng.uniform(2, 6)
        elif i in slow:
            cover = rng.uniform(150, 400)
        else:
            cover = rng.uniform(15, 75)
        if rate_per_day[i] == 0:  # nothing sold lately: leftover stock that is not moving
            p["stock_on_hand"] = int(rng.integers(5, 60))
            continue
        p["stock_on_hand"] = int(max(0, round(rate_per_day[i] * cover + (rng.integers(5, 40) if i in slow else 0))))

    return DemoStore(products=products, orders=orders, lines=lines, refunds=refunds, truth=truth)


def write_csvs(store: DemoStore, folder: Path) -> dict[str, Path]:
    folder.mkdir(parents=True, exist_ok=True)

    def money(minor: int | None) -> str:
        return "" if minor is None else f"{minor / 100:.2f}"

    def write(name: str, header: list[str], rows: list[list[Any]]) -> None:
        with (folder / f"{name}.csv").open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(header)
            w.writerows(rows)

    write("products", ["sku", "name", "category", "unit_cost", "stock_on_hand", "lead_time_days"],
          [[p["sku"], p["name"], p["category"], money(p["unit_cost_minor"]), p["stock_on_hand"],
            p["lead_time_days"]] for p in store.products])
    write("orders", ["external_order_id", "ordered_at", "status", "currency", "external_customer_id", "region"],
          [[o["external_order_id"], o["ordered_at"], o["status"], o["currency"], o["external_customer_id"],
            o["region"]] for o in store.orders])
    write("order_items", ["external_order_id", "external_line_id", "sku", "quantity", "unit_price", "line_discount"],
          [[ln["external_order_id"], ln["external_line_id"], ln["sku"], ln["quantity"],
            money(ln["unit_price_minor"]), money(ln["discount_minor"])] for ln in store.lines])
    write("refunds", ["external_refund_id", "external_line_id", "external_order_id", "refunded_at", "amount",
                      "returned_quantity"],
          [[r["external_refund_id"], r["external_line_id"], r["external_order_id"], r["refunded_at"],
            money(r["amount_minor"]), r["returned_quantity"]] for r in store.refunds])
    return {k: folder / f"{k}.csv" for k in ("products", "orders", "order_items", "refunds")}


if __name__ == "__main__":  # python -m app.demo_data.generator /path/to/out
    import json
    import sys
    import time as _time

    out = Path(sys.argv[1] if len(sys.argv) > 1 else "demo_store")
    began = _time.perf_counter()
    s = generate()
    write_csvs(s, out)
    (out / "ground_truth.json").write_text(json.dumps(s.truth.to_dict(), indent=1))
    customers_seen = len({o["external_customer_id"] for o in s.orders if o["external_customer_id"]})
    print(f"{len(s.orders)} orders, {len(s.lines)} lines, {len(s.refunds)} refunds, {len(s.products)} products, "
          f"{customers_seen} customers in {_time.perf_counter() - began:.1f}s -> {out}")
