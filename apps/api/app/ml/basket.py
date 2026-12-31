"""Market basket analysis: which products are bought together (Apriori, itemsets of two).

Transactions are eligible orders (paid, fulfilled, completed); an order's items are its distinct
products. Apriori's first pass keeps products in at least `min_item_orders` orders; the second
counts every pair of kept products that share an order. For each pair A, B:

    support(A, B)        = orders with both / all orders
    confidence(A -> B)   = orders with both / orders with A
    lift(A, B)           = confidence(A -> B) / (orders with B / all orders)
    p_value              = P(X >= observed) for X ~ Poisson(orders with A x orders with B / N),
                           the chance of seeing that many joint orders if A and B were bought
                           independently

Pairs need at least `min_pair_orders` joint orders, lift > 1 and p < 0.001 (with this many pairs
tested, a looser bar would surface coincidences). Lift says the two go together more often than
chance; it does not say one causes the other.
"""

from __future__ import annotations

import math
import time
from collections import defaultdict
from itertools import combinations, pairwise
from typing import Any

import numpy as np

from app.services.analytics.facts import StoreFacts

MIN_ITEM_ORDERS = 20
MIN_PAIR_ORDERS = 8
MAX_P_VALUE = 1e-3
MAX_RULES = 200


def _poisson_tail(k: int, mu: float) -> float:
    """P(X >= k) for X ~ Poisson(mu), computed in log space."""
    if k <= 0:
        return 1.0
    if mu <= 0:
        return 0.0
    term = math.exp(-mu + k * math.log(mu) - math.lgamma(k + 1))
    total, i = 0.0, k
    while term > 1e-300 and i < k + 10_000:
        total += term
        i += 1
        term *= mu / i
        if term < total * 1e-16:
            break
    return min(1.0, total)


def mine_pairs(f: StoreFacts, start_day: int | None = None, end_day: int | None = None,
               min_item_orders: int = MIN_ITEM_ORDERS, min_pair_orders: int = MIN_PAIR_ORDERS) -> dict[str, Any]:
    started = time.perf_counter()
    lm = f.o_eligible[f.l_order]
    if start_day is not None:
        lm &= f.o_day[f.l_order] >= start_day
    if end_day is not None:
        lm &= f.o_day[f.l_order] < end_day
    pairs_op = np.unique(np.stack([f.l_order[lm], f.l_product[lm]]), axis=1) if lm.any() else np.zeros((2, 0), int)
    n_orders = int(np.unique(pairs_op[0]).size)
    if n_orders == 0:
        return {"available": False, "reason": "No eligible orders.", "rules": []}
    item_orders = np.bincount(pairs_op[1], minlength=len(f.skus))
    frequent = item_orders >= min_item_orders
    keep = frequent[pairs_op[1]]
    orders, items = pairs_op[0][keep], pairs_op[1][keep]
    counts: dict[tuple[int, int], int] = defaultdict(int)
    multi = 0
    if orders.size:
        bounds = np.flatnonzero(np.r_[True, orders[1:] != orders[:-1], True])
        for a, b in pairwise(bounds):
            if b - a < 2:
                continue
            multi += 1
            for x, y in combinations(items[a:b].tolist(), 2):
                counts[(x, y) if x < y else (y, x)] += 1
    rules = []
    for (a, b), both in counts.items():
        if both < min_pair_orders:
            continue
        na, nb = int(item_orders[a]), int(item_orders[b])
        expected = na * nb / n_orders
        lift = both / expected if expected else 0.0
        if lift <= 1:
            continue
        p = _poisson_tail(both, expected)
        if p >= MAX_P_VALUE:
            continue
        rules.append({
            "a_sku": f.skus[a], "a_name": f.product_names[a], "a_category": f.categories[f.p_category[a]],
            "b_sku": f.skus[b], "b_name": f.product_names[b], "b_category": f.categories[f.p_category[b]],
            "orders_together": both,
            "support": round(both / n_orders, 5),
            "confidence_a_to_b": round(both / na, 4),
            "confidence_b_to_a": round(both / nb, 4),
            "lift": round(lift, 2),
            "p_value": float(f"{p:.2e}"),
        })
    rules.sort(key=lambda r: (-r["lift"], -r["orders_together"], r["a_sku"], r["b_sku"]))
    return {
        "available": True,
        "rules": rules[:MAX_RULES],
        "report": {
            "method": "Apriori, itemsets of two",
            "transactions": n_orders,
            "multi_item_transactions": multi,
            "frequent_products": int(frequent.sum()),
            "candidate_pairs": len(counts),
            "significant_pairs": len(rules),
            "thresholds": {"min_item_orders": min_item_orders, "min_pair_orders": min_pair_orders,
                           "min_lift": 1.0, "max_p_value": MAX_P_VALUE},
            "seconds": round(time.perf_counter() - started, 3),
            "caveat": "Bought together more often than chance; not evidence that one causes the other.",
        },
    }


def evaluate_against_planted(rules: list[dict[str, Any]], planted: list[tuple[str, str]], top: int = 30) -> dict[str, Any]:
    """Synthetic data only: how many of the generator's planted bundles the top rules recover."""
    truth = {tuple(sorted(p)) for p in planted}
    found = [tuple(sorted((r["a_sku"], r["b_sku"]))) for r in rules]
    top_found = set(found[:top])
    hits = len(truth & top_found)
    return {"planted": len(truth), "top_k": top, "recovered_in_top_k": hits,
            "precision_at_k": round(hits / max(1, min(top, len(found))), 4),
            "recall_at_k": round(hits / max(1, len(truth)), 4),
            "recovered_anywhere": len(truth & set(found))}
