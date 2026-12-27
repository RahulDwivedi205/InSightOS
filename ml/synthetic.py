"""Deterministic synthetic store portfolios for the offline benchmarks (PRD 6.1.2, 7.2).

No merchant data: every number comes from a seeded generator, so the benchmark is reproducible and
safe to commit. Structure per store: categories of SKUs with weekly and yearly seasonality, trend,
Poisson noise (low-volume SKUs are naturally intermittent), and a few unlabeled promotions as
realistic nuisance variation. Optionally, labeled spikes and drops are injected into the holdout
window only (the latest 20% of days), at store or category level, lasting 1-3 days.

Bump GENERATOR_VERSION whenever the output changes.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np

GENERATOR_VERSION = "synthetic-1.0.0"
START = date(2025, 12, 1)


@dataclass
class Event:
    scope_type: str
    scope_key: str
    start: int
    length: int
    kind: str  # spike | drop
    factor: float

    @property
    def end(self) -> int:
        return self.start + self.length - 1


@dataclass
class SyntheticStore:
    name: str
    dates: list[date]
    sku_units: dict[str, np.ndarray]
    sku_category: dict[str, str]
    sku_price_minor: dict[str, int]
    events: list[Event] = field(default_factory=list)
    holdout_start: int = 0
    promotions: list[tuple[str, int, int]] = field(default_factory=list)  # (category, start, days)

    def category_arrays(self) -> dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]]:
        """(net_sales_minor, units, orders) per category; orders ~ units / basket size."""
        out: dict[str, list[np.ndarray]] = {}
        # Stable per-store seed (built-in hash() is randomized per process).
        rng = np.random.default_rng(int(hashlib.sha256(self.name.encode()).hexdigest()[:8], 16))
        for sku, units in self.sku_units.items():
            cat = self.sku_category[sku]
            sales = units * self.sku_price_minor[sku]
            acc = out.setdefault(cat, [np.zeros(len(self.dates)), np.zeros(len(self.dates))])
            acc[0] += sales
            acc[1] += units
        result = {}
        for cat, (sales, units) in out.items():
            orders = np.maximum(np.round(units / 1.6 + rng.normal(0, 0.5, len(units))), 0)
            orders = np.where(units > 0, np.maximum(orders, 1), 0)
            result[cat] = (sales, units, orders)
        return result

    def store_arrays(self, cats=None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        cats = cats or self.category_arrays()
        return tuple(sum(v[i] for v in cats.values()) for i in range(3))  # type: ignore[return-value]


def _store(rng: np.random.Generator, name: str, days: int, inject: bool) -> SyntheticStore:
    t = np.arange(days)
    dates = [START + timedelta(days=int(i)) for i in t]
    weekday = np.array([d.weekday() for d in dates])
    n_cats = int(rng.integers(3, 6))
    sku_units: dict[str, np.ndarray] = {}
    sku_category: dict[str, str] = {}
    prices: dict[str, int] = {}
    holdout_start = days - math.ceil(0.2 * days)

    promotions: list[tuple[str, int, int]] = []
    for c in range(n_cats):
        cat = f"Category-{c}"
        uplift = np.ones(days)
        for _ in range(int(rng.integers(2, 5))):
            s = int(rng.integers(0, days - 7))
            length = int(rng.integers(3, 8))
            uplift[s : s + length] *= rng.uniform(1.25, 1.4)
            promotions.append((cat, s, length))
        weekly = 1 + rng.uniform(0.1, 0.5) * np.array([0, 0, 0, 0, 0.3, 1, 0.8])[weekday]
        yearly = 1 + rng.uniform(0, 0.3) * np.sin(2 * np.pi * (t + rng.integers(0, 365)) / 365)
        for k in range(int(rng.integers(3, 7))):
            sku = f"{cat[:1]}{c}-SKU-{k}"
            base = float(np.exp(rng.uniform(np.log(0.3), np.log(25))))
            trend = 1 + rng.uniform(-0.2, 0.4) * t / days
            lam = base * weekly * yearly * trend * uplift
            sku_units[sku] = rng.poisson(lam).astype(float)
            sku_category[sku] = cat
            prices[sku] = int(rng.integers(200, 3000)) * 100

    store = SyntheticStore(
        name, dates, sku_units, sku_category, prices, holdout_start=holdout_start, promotions=promotions
    )
    if inject:
        _inject(rng, store, days)
    return store


def _inject(rng: np.random.Generator, store: SyntheticStore, days: int) -> None:
    cats = sorted(set(store.sku_category.values()))
    taken: list[tuple[int, int]] = []
    for _ in range(int(rng.integers(4, 7))):
        for _attempt in range(50):
            length = 1 if rng.random() < 0.7 else int(rng.integers(2, 4))
            start = int(rng.integers(store.holdout_start, days - length))
            if all(abs(start - s) >= 7 for s, _ in taken):
                break
        else:
            continue
        taken.append((start, length))
        kind = "spike" if rng.random() < 0.5 else "drop"
        factor = rng.uniform(2.0, 3.5) if kind == "spike" else rng.uniform(0.15, 0.5)
        if rng.random() < 0.4:
            scope_type, scope_key, members = "store", "all", list(store.sku_units)
        else:
            cat = cats[int(rng.integers(0, len(cats)))]
            scope_type, scope_key = "category", cat
            members = [s for s, c in store.sku_category.items() if c == cat]
        for sku in members:
            seg = store.sku_units[sku][start : start + length]
            store.sku_units[sku][start : start + length] = np.round(seg * factor)
        store.events.append(Event(scope_type, scope_key, start, length, kind, round(float(factor), 3)))


def generate(seed: int, n_stores: int, days: int = 365, inject: bool = False) -> list[SyntheticStore]:
    rng = np.random.default_rng(seed)
    return [_store(rng, f"store-{i:02d}", days, inject) for i in range(n_stores)]


def fingerprint(stores: list[SyntheticStore]) -> str:
    """SHA-256 over every generated number, recorded in the manifest (PRD 6.1.1)."""
    h = hashlib.sha256()
    for s in stores:
        for sku in sorted(s.sku_units):
            h.update(sku.encode())
            h.update(s.sku_units[sku].astype(np.int64).tobytes())
        for e in s.events:
            h.update(repr(e).encode())
    return h.hexdigest()
