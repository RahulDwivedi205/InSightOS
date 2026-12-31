"""Customer models: RFM segmentation (rules vs K-Means) and churn prediction.

Everything here works on StoreFacts arrays and numpy (plus native XGBoost), so the API image
stays free of scikit-learn (see app/ml/config.py).

Segmentation
  RFM per customer at `as_of`: recency (days since last eligible order), frequency (eligible
  orders), monetary (net item sales). Rule segments, first match wins:
    new          first order in the last 30 days
    inactive     no order for more than 180 days
    at_risk      2+ orders, and silent for more than max(60 days, 2x their median gap)
    high_value   top 10% by monetary value
    loyal        4+ orders and an order in the last 60 days
    occasional   everyone else
  K-Means on standardized log(1 + R, F, M), k chosen by silhouette from 3-7, is compared with
  the rules on the same features (silhouette, Davies-Bouldin) and their agreement (adjusted
  Rand index). The rules are what the product shows: they are explainable to a merchant.

Churn
  Definition: a customer with at least one eligible order on or before snapshot date T, whose
  last order is within 365 days of T, churns if they place no eligible order in (T, T + 90].
  Time-based validation with no look-ahead: training snapshots end their label windows before
  the selection snapshot's features begin to be scored, and the selection snapshot's labels end
  where the test snapshot starts:
    train      T = as_of - 270, - 300, - 330
    selection  T = as_of - 180   (labels end at as_of - 90)
    test       T = as_of - 90    (labels end at as_of)
  Candidates: a recency-ratio baseline, logistic regression, random forest (XGBoost's random
  forest mode) and gradient-boosted trees (XGBoost). The champion has the best PR-AUC on the
  selection snapshot; its decision threshold maximizes F1 there; all reported metrics are on
  the test snapshot. Current customers are scored by the champion refit on every labeled
  snapshot. Risk factors come from TreeSHAP contributions (XGBoost) or coefficient x value
  (logistic regression): associations in the data, not causes.
"""

from __future__ import annotations

import itertools
import time
from dataclasses import dataclass
from datetime import date
from typing import Any

import numpy as np
import xgboost as xgb

from app.services.analytics.facts import StoreFacts

SEED = 20261231
SEGMENTS = ("new", "inactive", "at_risk", "high_value", "loyal", "occasional")
SEGMENT_LABELS = {
    "new": "New customers", "inactive": "Inactive", "at_risk": "At risk", "high_value": "High value",
    "loyal": "Loyal", "occasional": "Occasional",
}
CHURN_HORIZON = 90
CHURN_ACTIVE_WITHIN = 365
TRAIN_OFFSETS = (270, 300, 330)
SELECTION_OFFSET = 180
TEST_OFFSET = 90
MIN_CHURN_ROWS = 200
FEATURES = (
    "recency_days", "frequency", "monetary_minor_log", "tenure_days", "avg_gap_days", "recency_gap_ratio",
    "orders_last_90", "orders_prev_90", "aov_minor_log", "refund_share", "discount_share", "categories",
)
FEATURE_TEXT = {
    "recency_days": "days since the last order",
    "frequency": "number of orders",
    "monetary_minor_log": "lifetime spend",
    "tenure_days": "time as a customer",
    "avg_gap_days": "usual gap between orders",
    "recency_gap_ratio": "silence compared with their usual gap",
    "orders_last_90": "orders in the last 90 days",
    "orders_prev_90": "orders 91-180 days ago",
    "aov_minor_log": "average order value",
    "refund_share": "share of spend refunded",
    "discount_share": "share of spend discounted",
    "categories": "number of categories bought",
}


# ------------------------------------------------------------------ RFM --------------------------

@dataclass
class CustomerTable:
    """Per-customer figures from orders before `cutoff` (exclusive)."""

    index: np.ndarray        # customer index into facts.customers
    first_day: np.ndarray
    last_day: np.ndarray
    frequency: np.ndarray
    monetary: np.ndarray
    gross: np.ndarray
    refund: np.ndarray
    discount: np.ndarray
    median_gap: np.ndarray
    orders_last_90: np.ndarray
    orders_prev_90: np.ndarray
    categories: np.ndarray


def customer_table(f: StoreFacts, cutoff: int) -> CustomerTable:
    om = f.o_eligible & (f.o_customer >= 0) & (f.o_day < cutoff)
    lm = om[f.l_order]
    nc = len(f.customers)
    cust_o, day_o = f.o_customer[om], f.o_day[om]
    freq = np.bincount(cust_o, minlength=nc)
    first = np.full(nc, np.iinfo(np.int64).max)
    last = np.full(nc, np.iinfo(np.int64).min)
    np.minimum.at(first, cust_o, day_o)
    np.maximum.at(last, cust_o, day_o)
    cust_l = f.o_customer[f.l_order[lm]]
    gross = np.bincount(cust_l, weights=f.l_gross[lm], minlength=nc)
    refund = np.bincount(cust_l, weights=f.l_refund[lm], minlength=nc)
    discount = np.bincount(cust_l, weights=f.l_discount[lm], minlength=nc)
    last90 = np.bincount(cust_o[day_o >= cutoff - 90], minlength=nc)
    prev90 = np.bincount(cust_o[(day_o >= cutoff - 180) & (day_o < cutoff - 90)], minlength=nc)
    cat_pairs = np.unique(np.stack([cust_l, f.p_category[f.l_product[lm]]]), axis=1) if lm.any() else np.zeros((2, 0), int)
    cats = np.bincount(cat_pairs[0], minlength=nc)
    # Median gap between consecutive order days per customer.
    order = np.lexsort((day_o, cust_o))
    c_sorted, d_sorted = cust_o[order], day_o[order]
    same = c_sorted[1:] == c_sorted[:-1]
    gaps = (d_sorted[1:] - d_sorted[:-1])[same]
    gap_owner = c_sorted[1:][same]
    median_gap = np.full(nc, np.nan)
    if gaps.size:
        g_order = np.lexsort((gaps, gap_owner))
        g_owner, g_vals = gap_owner[g_order], gaps[g_order]
        bounds = np.flatnonzero(np.r_[True, g_owner[1:] != g_owner[:-1], True])
        for a, b in itertools.pairwise(bounds):
            median_gap[g_owner[a]] = float(np.median(g_vals[a:b]))
    have = np.flatnonzero(freq > 0)
    return CustomerTable(
        index=have, first_day=first[have], last_day=last[have], frequency=freq[have],
        monetary=(gross - discount - refund)[have], gross=gross[have], refund=refund[have],
        discount=discount[have], median_gap=median_gap[have], orders_last_90=last90[have],
        orders_prev_90=prev90[have], categories=cats[have],
    )


def _quintile_scores(values: np.ndarray, higher_is_better: bool = True) -> np.ndarray:
    """1-5 by rank (ties share their average rank)."""
    if values.size == 0:
        return values.astype(int)
    order = np.argsort(values, kind="stable")
    ranks = np.empty(values.size)
    ranks[order] = np.arange(values.size)
    # average ranks over ties
    _uniq, inverse = np.unique(values, return_inverse=True)
    sums = np.bincount(inverse, weights=ranks)
    counts = np.bincount(inverse)
    avg = (sums / counts)[inverse]
    score = np.minimum(5, 1 + (avg / max(1, values.size) * 5).astype(int))
    return score if higher_is_better else 6 - score


def rule_segments(t: CustomerTable, as_of: int) -> np.ndarray:
    recency = as_of - t.last_day
    since_first = as_of - t.first_day
    top_value = np.quantile(t.monetary, 0.9) if t.monetary.size else 0
    silent_limit = np.maximum(60, 2 * np.nan_to_num(t.median_gap, nan=30))
    seg = np.full(t.index.size, "occasional", dtype=object)
    rules = [
        ("loyal", (t.frequency >= 4) & (recency <= 60)),
        ("high_value", t.monetary >= top_value),
        ("at_risk", (t.frequency >= 2) & (recency > silent_limit)),
        ("inactive", recency > 180),
        ("new", since_first <= 30),
    ]
    for name, mask in rules:  # applied lowest priority first, so the last match wins
        seg[mask] = name
    return seg


def _standardized_rfm(t: CustomerTable, as_of: int) -> np.ndarray:
    X = np.column_stack([np.log1p(as_of - t.last_day), np.log1p(t.frequency), np.log1p(np.maximum(t.monetary, 0))])
    sd = X.std(axis=0)
    return (X - X.mean(axis=0)) / np.where(sd > 0, sd, 1)


def kmeans(X: np.ndarray, k: int, rng: np.random.Generator, iters: int = 100, inits: int = 5) -> tuple[np.ndarray, np.ndarray, float]:
    best = (None, None, np.inf)
    for _ in range(inits):
        centers = [X[rng.integers(len(X))]]
        for _ in range(1, k):  # k-means++
            d2 = np.min(((X[:, None, :] - np.array(centers)[None]) ** 2).sum(-1), axis=1)
            centers.append(X[rng.choice(len(X), p=d2 / d2.sum())])
        C = np.array(centers)
        for _ in range(iters):
            labels = np.argmin(((X[:, None, :] - C[None]) ** 2).sum(-1), axis=1)
            newC = np.array([X[labels == j].mean(axis=0) if (labels == j).any() else C[j] for j in range(k)])
            if np.allclose(newC, C):
                break
            C = newC
        inertia = float(((X - C[labels]) ** 2).sum())
        if inertia < best[2]:
            best = (labels, C, inertia)
    return best  # type: ignore[return-value]


def silhouette(X: np.ndarray, labels: np.ndarray, rng: np.random.Generator, sample: int = 2000) -> float | None:
    uniq = np.unique(labels)
    if uniq.size < 2:
        return None
    idx = rng.choice(len(X), size=min(sample, len(X)), replace=False)
    Xs, ls = X[idx], labels[idx]
    D = np.sqrt(((Xs[:, None, :] - Xs[None]) ** 2).sum(-1))
    a = np.zeros(len(idx))
    b = np.full(len(idx), np.inf)
    for c in np.unique(ls):
        m = ls == c
        total = D[:, m].sum(axis=1)
        count = int(m.sum())
        a = np.where(m, total / max(count - 1, 1), a)  # own cluster, excluding the point itself
        b = np.where(~m, np.minimum(b, total / count), b)
    s = (b - a) / np.maximum(a, b)
    return round(float(np.nanmean(s)), 4)


def davies_bouldin(X: np.ndarray, labels: np.ndarray) -> float | None:
    uniq = np.unique(labels)
    if uniq.size < 2:
        return None
    C = np.array([X[labels == c].mean(axis=0) for c in uniq])
    S = np.array([np.sqrt(((X[labels == c] - C[i]) ** 2).sum(-1)).mean() for i, c in enumerate(uniq)])
    M = np.sqrt(((C[:, None] - C[None]) ** 2).sum(-1))
    R = (S[:, None] + S[None]) / np.where(M > 0, M, np.inf)
    np.fill_diagonal(R, 0)
    return round(float(R.max(axis=1).mean()), 4)


def adjusted_rand(a: np.ndarray, b: np.ndarray) -> float:
    _, ai = np.unique(a, return_inverse=True)
    _, bi = np.unique(b, return_inverse=True)
    table = np.zeros((ai.max() + 1, bi.max() + 1))
    np.add.at(table, (ai, bi), 1)
    comb = lambda x: x * (x - 1) / 2
    sum_ij = comb(table).sum()
    sum_a = comb(table.sum(axis=1)).sum()
    sum_b = comb(table.sum(axis=0)).sum()
    n = comb(table.sum())
    expected = sum_a * sum_b / n if n else 0
    maximum = (sum_a + sum_b) / 2
    return round(float((sum_ij - expected) / (maximum - expected)), 4) if maximum != expected else 1.0


def segment_customers(f: StoreFacts, as_of: int) -> dict[str, Any]:
    started = time.perf_counter()
    rng = np.random.default_rng(SEED)
    t = customer_table(f, as_of)
    if t.index.size < 20:
        return {"available": False, "reason": "Fewer than 20 customers with orders."}
    seg = rule_segments(t, as_of)
    X = _standardized_rfm(t, as_of)
    candidates = []
    for k in range(3, 8):
        labels, _centers, inertia = kmeans(X, k, rng)
        candidates.append({"k": k, "labels": labels, "inertia": round(inertia, 2),
                           "silhouette": silhouette(X, labels, np.random.default_rng(SEED))})
    best = max(candidates, key=lambda c: c["silhouette"] or -1)
    rule_codes = np.unique(seg, return_inverse=True)[1]
    recency = as_of - t.last_day
    profiles = []
    for c in range(best["k"]):
        m = best["labels"] == c
        names, counts = np.unique(seg[m], return_counts=True)
        profiles.append({
            "cluster": c, "customers": int(m.sum()),
            "median_recency_days": int(np.median(recency[m])), "median_frequency": float(np.median(t.frequency[m])),
            "median_monetary_minor": int(np.median(t.monetary[m])),
            "dominant_rule_segment": str(names[np.argmax(counts)]),
            "dominant_share": round(float(counts.max() / m.sum()), 3),
        })
    segments = []
    for name in SEGMENTS:
        m = seg == name
        if not m.any():
            continue
        segments.append({"segment": name, "label": SEGMENT_LABELS[name], "customers": int(m.sum()),
                         "median_recency_days": int(np.median(recency[m])),
                         "median_frequency": float(np.median(t.frequency[m])),
                         "monetary_minor": int(t.monetary[m].sum()),
                         "share_of_revenue": round(float(t.monetary[m].sum() / max(t.monetary.sum(), 1)), 4)})
    r = _quintile_scores(recency.astype(float), higher_is_better=False)
    fq = _quintile_scores(t.frequency.astype(float))
    mo = _quintile_scores(t.monetary.astype(float))
    return {
        "available": True,
        "table": t,
        "segments_per_customer": seg,
        "rfm_codes": [f"{a}{b}{c}" for a, b, c in zip(r, fq, mo, strict=True)],
        "clusters": best["labels"],
        "report": {
            "as_of": date.fromordinal(as_of).isoformat(),
            "customers": int(t.index.size),
            "segments": segments,
            "rules": "new <= 30 days since first order; inactive > 180 days silent; at_risk 2+ orders and silent "
                     "> max(60, 2x median gap); high_value top 10% spend; loyal 4+ orders and active within 60 days",
            "kmeans": {
                "features": ["log1p(recency_days)", "log1p(frequency)", "log1p(monetary)"],
                "standardized": True,
                "k_searched": [c["k"] for c in candidates],
                "silhouette_by_k": {str(c["k"]): c["silhouette"] for c in candidates},
                "chosen_k": best["k"],
                "profiles": profiles,
            },
            "comparison": {
                "rules_silhouette": silhouette(X, rule_codes, np.random.default_rng(SEED)),
                "kmeans_silhouette": best["silhouette"],
                "rules_davies_bouldin": davies_bouldin(X, rule_codes),
                "kmeans_davies_bouldin": davies_bouldin(X, best["labels"]),
                "adjusted_rand_index": adjusted_rand(seg.astype(str), best["labels"]),
                "chosen_for_product": "rules",
                "why": "Rule segments are what a merchant can act on and explain; K-Means is reported to show "
                       "how well they separate customers in RFM space.",
            },
            "seconds": round(time.perf_counter() - started, 3),
        },
    }


# ------------------------------------------------------------------ churn ------------------------

def churn_features(t: CustomerTable, cutoff: int) -> np.ndarray:
    recency = (cutoff - t.last_day).astype(float)
    tenure = (cutoff - t.first_day).astype(float)
    avg_gap = np.where(t.frequency > 1, tenure / np.maximum(t.frequency - 1, 1), np.nan)
    gap_for_ratio = np.where(np.isfinite(t.median_gap), t.median_gap, np.where(np.isfinite(avg_gap), avg_gap, 60.0))
    gross = np.maximum(t.gross, 1)
    return np.column_stack([
        recency, t.frequency.astype(float), np.log1p(np.maximum(t.monetary, 0)), tenure,
        np.nan_to_num(avg_gap, nan=tenure), recency / np.maximum(gap_for_ratio, 1),
        t.orders_last_90.astype(float), t.orders_prev_90.astype(float),
        np.log1p(np.maximum(t.monetary, 0) / np.maximum(t.frequency, 1)),
        t.refund / gross, t.discount / gross, t.categories.astype(float),
    ])


def churn_snapshot(f: StoreFacts, cutoff: int, labeled: bool = True) -> tuple[np.ndarray, np.ndarray | None, np.ndarray]:
    """(features, labels or None, customer indices) for customers active within 365 days of cutoff."""
    t = customer_table(f, cutoff)
    keep = (cutoff - t.last_day) <= CHURN_ACTIVE_WITHIN
    X = churn_features(t, cutoff)[keep]
    idx = t.index[keep]
    if not labeled:
        return X, None, idx
    window = f.o_eligible & (f.o_customer >= 0) & (f.o_day >= cutoff) & (f.o_day < cutoff + CHURN_HORIZON)
    bought = np.zeros(len(f.customers), dtype=bool)
    bought[f.o_customer[window]] = True
    return X, (~bought[idx]).astype(float), idx


def roc_auc(y: np.ndarray, p: np.ndarray) -> float | None:
    pos, neg = y == 1, y == 0
    if not pos.any() or not neg.any():
        return None
    order = np.argsort(p, kind="stable")
    ranks = np.empty(len(p))
    ranks[order] = np.arange(1, len(p) + 1)
    _, inv = np.unique(p, return_inverse=True)  # average ranks for ties
    ranks = (np.bincount(inv, weights=ranks) / np.bincount(inv))[inv]
    return round(float((ranks[pos].sum() - pos.sum() * (pos.sum() + 1) / 2) / (pos.sum() * neg.sum())), 4)


def pr_auc(y: np.ndarray, p: np.ndarray) -> float | None:
    """Average precision (area under the precision-recall curve, step-wise)."""
    if not (y == 1).any():
        return None
    order = np.argsort(-p, kind="stable")
    ys = y[order]
    tp = np.cumsum(ys)
    precision = tp / np.arange(1, len(ys) + 1)
    return round(float((precision * ys).sum() / ys.sum()), 4)


def threshold_metrics(y: np.ndarray, p: np.ndarray, threshold: float) -> dict[str, float | None]:
    pred = p >= threshold
    tp = float(((pred) & (y == 1)).sum())
    fp = float(((pred) & (y == 0)).sum())
    fn = float(((~pred) & (y == 1)).sum())
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = 2 * precision * recall / (precision + recall) if precision and recall else None
    r = lambda v: None if v is None else round(v, 4)
    return {"threshold": round(threshold, 4), "precision": r(precision), "recall": r(recall), "f1": r(f1)}


def best_f1_threshold(y: np.ndarray, p: np.ndarray) -> float:
    grid = np.unique(np.quantile(p, np.linspace(0.05, 0.95, 37)))
    scores = [(threshold_metrics(y, p, t)["f1"] or 0, t) for t in grid]
    return float(max(scores)[1]) if scores else 0.5


def calibration(y: np.ndarray, p: np.ndarray, bins: int = 10) -> list[dict[str, float]]:
    edges = np.linspace(0, 1, bins + 1)
    out = []
    for lo, hi in itertools.pairwise(edges):
        m = (p >= lo) & (p < hi if hi < 1 else p <= hi)
        if m.sum() >= 5:
            out.append({"bin": f"{lo:.1f}-{hi:.1f}", "customers": int(m.sum()),
                        "mean_predicted": round(float(p[m].mean()), 4), "observed_rate": round(float(y[m].mean()), 4)})
    return out


class LogisticModel:
    name = "logistic_regression"

    def fit(self, X: np.ndarray, y: np.ndarray, l2: float = 1.0) -> LogisticModel:
        self.mu, sd = X.mean(axis=0), X.std(axis=0)
        self.sd = np.where(sd > 0, sd, 1)
        Z = np.column_stack([np.ones(len(X)), (X - self.mu) / self.sd])
        w = np.zeros(Z.shape[1])
        reg = np.full(Z.shape[1], l2)
        reg[0] = 0
        for _ in range(50):  # Newton-Raphson (IRLS) with L2
            p = 1 / (1 + np.exp(-np.clip(Z @ w, -30, 30)))
            grad = Z.T @ (p - y) + reg * w
            H = (Z * (p * (1 - p))[:, None]).T @ Z + np.diag(reg)
            step = np.linalg.solve(H, grad)
            w -= step
            if np.abs(step).max() < 1e-6:
                break
        self.w = w
        return self

    def predict(self, X: np.ndarray) -> np.ndarray:
        Z = (X - self.mu) / self.sd
        return 1 / (1 + np.exp(-np.clip(self.w[0] + Z @ self.w[1:], -30, 30)))

    def contributions(self, X: np.ndarray) -> np.ndarray:
        return ((X - self.mu) / self.sd) * self.w[1:]

    def importance(self) -> dict[str, float]:
        return {n: round(float(abs(c)), 4) for n, c in zip(FEATURES, self.w[1:], strict=True)}


class TreeModel:
    def __init__(self, name: str, params: dict[str, Any], rounds: int):
        self.name, self.params, self.rounds = name, params, rounds

    def fit(self, X: np.ndarray, y: np.ndarray) -> TreeModel:
        self.booster = xgb.train(self.params, xgb.DMatrix(X, label=y, feature_names=list(FEATURES)),
                                 num_boost_round=self.rounds)
        return self

    def predict(self, X: np.ndarray) -> np.ndarray:
        return self.booster.predict(xgb.DMatrix(X, feature_names=list(FEATURES)))

    def contributions(self, X: np.ndarray) -> np.ndarray:
        """TreeSHAP values per feature (log-odds), bias column dropped."""
        return self.booster.predict(xgb.DMatrix(X, feature_names=list(FEATURES)), pred_contribs=True)[:, :-1]

    def importance(self) -> dict[str, float]:
        gain = self.booster.get_score(importance_type="gain")
        total = sum(gain.values()) or 1
        return {n: round(gain.get(n, 0.0) / total, 4) for n in FEATURES}


class RecencyBaseline:
    """No training: silence relative to the customer's usual gap, squashed to (0, 1)."""

    name = "recency_baseline"

    def fit(self, X: np.ndarray, y: np.ndarray) -> RecencyBaseline:
        return self

    def predict(self, X: np.ndarray) -> np.ndarray:
        ratio = X[:, FEATURES.index("recency_gap_ratio")]
        return 1 - np.exp(-ratio / 2)

    def importance(self) -> dict[str, float]:
        return {"recency_gap_ratio": 1.0}


def _candidates() -> list[Any]:
    common = {"objective": "binary:logistic", "eval_metric": "logloss", "seed": SEED, "nthread": 2, "tree_method": "hist"}
    return [
        RecencyBaseline(),
        LogisticModel(),
        TreeModel("random_forest", {**common, "num_parallel_tree": 200, "subsample": 0.632,
                                    "colsample_bynode": 0.6, "learning_rate": 1.0, "max_depth": 8,
                                    "min_child_weight": 5}, rounds=1),
        TreeModel("xgboost", {**common, "max_depth": 3, "learning_rate": 0.05, "subsample": 0.8,
                              "colsample_bytree": 0.8, "min_child_weight": 5, "reg_lambda": 1.0}, rounds=300),
    ]


def _explain(model: Any, X: np.ndarray, top: int = 3) -> list[list[dict[str, Any]]]:
    if not hasattr(model, "contributions"):
        ratio = X[:, FEATURES.index("recency_gap_ratio")]
        return [[{"feature": "recency_gap_ratio", "text": FEATURE_TEXT["recency_gap_ratio"],
                  "value": round(float(r), 2), "effect": "raises"}] for r in ratio]
    contrib = model.contributions(X)
    out = []
    for i in range(len(X)):
        order = np.argsort(-contrib[i])[:top]
        out.append([{"feature": FEATURES[j], "text": FEATURE_TEXT[FEATURES[j]], "value": round(float(X[i, j]), 2),
                     "effect": "raises" if contrib[i, j] > 0 else "lowers", "weight": round(float(contrib[i, j]), 3)}
                    for j in order if contrib[i, j] > 0] or [])
    return out


def train_churn(f: StoreFacts, as_of: int) -> dict[str, Any]:
    started = time.perf_counter()
    snaps: dict[str, list[tuple[np.ndarray, np.ndarray]]] = {"train": [], "selection": [], "test": []}
    first_day = int(f.o_day[f.o_eligible].min()) if f.o_eligible.any() else as_of
    for name, offsets in (("train", TRAIN_OFFSETS), ("selection", (SELECTION_OFFSET,)), ("test", (TEST_OFFSET,))):
        for off in offsets:
            cutoff = as_of - off
            if cutoff - first_day < 120:  # needs four months of history before the snapshot
                continue
            X, y, _ = churn_snapshot(f, cutoff)
            if len(X):
                snaps[name].append((X, y))
    sizes = {k: int(sum(len(x) for x, _ in v)) for k, v in snaps.items()}
    if sizes["train"] < MIN_CHURN_ROWS or sizes["selection"] < 50 or sizes["test"] < 50:
        return {"available": False, "reason": "Not enough customer history for a time-based churn evaluation "
                "(needs about 15 months of orders with customer ids).", "rows": sizes}

    def stack(parts):
        return np.vstack([x for x, _ in parts]), np.concatenate([y for _, y in parts])

    Xtr, ytr = stack(snaps["train"])
    Xsel, ysel = stack(snaps["selection"])
    Xte, yte = stack(snaps["test"])
    results = []
    fitted = {}
    for cand in _candidates():
        t0 = time.perf_counter()
        cand.fit(Xtr, ytr)
        fit_s = time.perf_counter() - t0
        psel = cand.predict(Xsel)
        thr = best_f1_threshold(ysel, psel)
        t1 = time.perf_counter()
        pte = cand.predict(Xte)
        infer_ms = (time.perf_counter() - t1) / max(len(Xte), 1) * 1000
        results.append({
            "model": cand.name,
            "selection": {"pr_auc": pr_auc(ysel, psel), "roc_auc": roc_auc(ysel, psel)},
            "test": {"roc_auc": roc_auc(yte, pte), "pr_auc": pr_auc(yte, pte),
                     "brier": round(float(np.mean((pte - yte) ** 2)), 4), **threshold_metrics(yte, pte, thr)},
            "calibration": calibration(yte, pte),
            "fit_seconds": round(fit_s, 3),
            "inference_ms_per_customer": round(infer_ms, 4),
            "feature_importance": cand.importance(),
        })
        fitted[cand.name] = (cand, thr)
    champion = max(results, key=lambda r: r["selection"]["pr_auc"] or 0)["model"]
    # Refit the champion on every labeled snapshot, then score customers as of today.
    model = next(c for c in _candidates() if c.name == champion)
    Xall = np.vstack([Xtr, Xsel, Xte])
    yall = np.concatenate([ytr, ysel, yte])
    model.fit(Xall, yall)
    Xnow, _, idx_now = churn_snapshot(f, as_of, labeled=False)
    proba = model.predict(Xnow) if len(Xnow) else np.zeros(0)
    return {
        "available": True,
        "champion": champion,
        "threshold": fitted[champion][1],
        "scores": dict(zip(idx_now.tolist(), proba.tolist(), strict=True)),
        "factors": dict(zip(idx_now.tolist(), _explain(model, Xnow), strict=True)),
        "report": {
            "definition": f"No eligible order in the {CHURN_HORIZON} days after the snapshot, among customers who "
                          f"ordered within {CHURN_ACTIVE_WITHIN} days before it.",
            "validation": "Time-based snapshots with no look-ahead: train T-270/-300/-330, model selection T-180, "
                          "test T-90 (days before the last data day). Metrics are on the test snapshot.",
            "rows": sizes,
            "churn_rate": {"train": round(float(ytr.mean()), 4), "selection": round(float(ysel.mean()), 4),
                           "test": round(float(yte.mean()), 4)},
            "features": list(FEATURES),
            "models": results,
            "champion": champion,
            "champion_rule": "Best PR-AUC on the selection snapshot (never the test snapshot).",
            "scored_customers": len(Xnow),
            "seconds": round(time.perf_counter() - started, 2),
            "caveat": "Risk factors are associations in past orders, not causes.",
        },
    }
