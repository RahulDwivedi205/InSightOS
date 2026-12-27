"""Anomaly benchmark (PRD 7.2): precision, recall, F1, false alerts/store/week, time-to-detect.

Labeled spikes and drops are injected into each store's holdout window (latest 20% of days). The
production scoring code (app.ml.anomaly) runs walk-forward over the full history; only alerts in
the holdout are evaluated. One scoring pass, then every detector mode is judged on the same scores.

Counting, per (scope, day) with both metrics merged:
- An event is detected if any alert hits its scope on one of its days; time-to-detect is the first
  alerting day minus the event start.
- Alerts on an event's scope and days are true positives.
- A store-level alert on a day with a category event, or a category alert on a day with a store
  event, is neutral: one real event moved the other scope too. It counts neither way.
- Any other alert is a false alert.

Run: PYTHONPATH=apps/api:. python -m ml.anomaly_benchmark
"""

from __future__ import annotations

import json
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

from app.ml import config
from app.ml.anomaly import METRICS, build_scopes, decide, score_series
from ml.synthetic import GENERATOR_VERSION, fingerprint, generate

SEED = 7202
N_STORES = 20
DAYS = 365
DETECTORS = ("baseline", "iforest", "combined")
REPORTS = Path(__file__).parent / "reports"


def run(seed: int = SEED, n_stores: int = N_STORES, days: int = DAYS) -> dict:
    started = time.perf_counter()
    stores = generate(seed, n_stores, days, inject=True)
    alerts: dict[str, set[tuple[str, str, str, int]]] = {d: set() for d in DETECTORS}
    for st in stores:
        cats = st.category_arrays()
        scopes = build_scopes(st.dates, st.store_arrays(cats), cats)
        for scope in scopes:
            for metric in METRICS:
                values = scope.net_sales if metric == "net_sales_minor" else scope.units
                scores = score_series(scope.dates, values, scope.orders, scope.mix)
                for det in DETECTORS:
                    mask, _ = decide(metric, values, scores, det)
                    for i in np.flatnonzero(mask):
                        if i >= st.holdout_start:
                            alerts[det].add((st.name, scope.scope_type, scope.scope_key, int(i)))

    holdout_weeks = sum((days - s.holdout_start) / 7 for s in stores)
    results = {}
    for det in DETECTORS:
        tp_alerts = fp = neutral = fp_promo = 0
        detected, ttd = 0, []
        by_kind: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        events_total = 0
        for st in stores:
            mine = {(t, k, i) for (s, t, k, i) in alerts[det] if s == st.name}
            matched: set[tuple[str, str, int]] = set()
            cat_event_days = {d for e in st.events if e.scope_type == "category" for d in range(e.start, e.end + 1)}
            store_event_days = {d for e in st.events if e.scope_type == "store" for d in range(e.start, e.end + 1)}
            promo_days = {(c, d) for c, s0, n in st.promotions for d in range(s0, s0 + n)}
            promo_any = {d for _, d in promo_days}
            for e in st.events:
                events_total += 1
                hits = sorted(i for (t, k, i) in mine if t == e.scope_type and k == e.scope_key and e.start <= i <= e.end)
                matched |= {(e.scope_type, e.scope_key, i) for i in hits}
                by_kind[e.kind][1] += 1
                if hits:
                    detected += 1
                    by_kind[e.kind][0] += 1
                    ttd.append(hits[0] - e.start)
            for a in mine:
                if a in matched:
                    tp_alerts += 1
                elif (a[0] == "store" and a[2] in cat_event_days) or (
                    a[0] == "category" and a[2] in store_event_days
                ):
                    neutral += 1
                else:
                    fp += 1
                    on_promo = (a[1], a[2]) in promo_days if a[0] == "category" else a[2] in promo_any
                    fp_promo += on_promo
        precision = tp_alerts / (tp_alerts + fp) if tp_alerts + fp else 0.0
        recall = detected / events_total if events_total else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        results[det] = {
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
            "false_alerts_per_store_week": round(fp / holdout_weeks, 4),
            "mean_time_to_detect_days": round(float(np.mean(ttd)), 2) if ttd else None,
            "events": events_total,
            "events_detected": detected,
            "true_positive_alerts": tp_alerts,
            "false_alerts": fp,
            "neutral_alerts": neutral,
            "false_alerts_on_unlabeled_promotions": fp_promo,
            "recall_by_kind": {k: round(v[0] / v[1], 4) for k, v in by_kind.items()},
        }

    best = max(DETECTORS, key=lambda d: (results[d]["f1"], -results[d]["false_alerts_per_store_week"]))
    return {
        "benchmark": "anomaly",
        "anomaly_version": config.ANOMALY_VERSION,
        "dataset": {
            "generator": GENERATOR_VERSION,
            "seed": seed,
            "stores": n_stores,
            "days": days,
            "holdout_fraction": 0.2,
            "sha256": fingerprint(stores),
        },
        "config": {
            "lookback_days": config.ANOMALY_LOOKBACK_DAYS,
            "robust_z_alert": config.ROBUST_Z_ALERT,
            "robust_z_support": config.ROBUST_Z_SUPPORT,
            "materiality": config.MATERIALITY,
            "iforest": config.IFOREST_PARAMS,
            "iforest_refit_days": config.IFOREST_REFIT_DAYS,
        },
        "targets": {"f1_min": 0.8, "false_alerts_per_store_week_max": 2.0},
        "results": results,
        "recommended_detector": best,
        "deployed_detector": config.DETECTOR,
        "runtime_seconds": round(time.perf_counter() - started, 1),
    }


def to_markdown(r: dict) -> str:
    lines = [
        "# Anomaly detection benchmark",
        "",
        (f"Synthetic holdout: {r['dataset']['stores']} stores × {r['dataset']['days']} days "
        f"(`{r['dataset']['generator']}`, seed {r['dataset']['seed']}, sha256 "
        f"`{r['dataset']['sha256'][:16]}…`). Labeled spikes/drops are injected into the latest 20% "
        "of days only; unlabeled promotions are left in as realistic noise. Synthetic results are a "
        "sanity gate, not evidence of real-world alert quality (PRD 7.2)."),
        "",
        "| Detector | Precision | Recall | F1 | False alerts / store / week | Mean time to detect (days) |",
        "|---|---|---|---|---|---|",
    ]
    for det, m in r["results"].items():
        mark = " (deployed)" if det == r["deployed_detector"] else ""
        lines.append(
            f"| {det}{mark} | {m['precision']:.3f} | {m['recall']:.3f} | {m['f1']:.3f} | "
            f"{m['false_alerts_per_store_week']:.3f} | {m['mean_time_to_detect_days']} |"
        )
    t = r["targets"]
    dep = r["results"][r["deployed_detector"]]
    passed = dep["f1"] >= t["f1_min"] and dep["false_alerts_per_store_week"] <= t["false_alerts_per_store_week_max"]
    lines += [
        "",
        f"Targets: F1 ≥ {t['f1_min']}, ≤ {t['false_alerts_per_store_week_max']} false alerts per store per week.",
        f"Deployed detector `{r['deployed_detector']}`: **{'meets' if passed else 'does not meet'}** the synthetic targets.",
        f"Best F1 on this benchmark: `{r['recommended_detector']}`.",
        "",
        (f"Events: {dep['events']} ({dep['events_detected']} detected by the deployed detector); "
        f"recall by kind: {dep['recall_by_kind']}."),
        "",
        (f"Of the deployed detector's {dep['false_alerts']} false alerts, "
        f"{dep['false_alerts_on_unlabeled_promotions']} fall on unlabeled promotion days: real "
        "unusual sales the generator deliberately leaves unlabeled. They count against precision "
        "here; a merchant would annotate them (PRD 7.2: seek merchant annotations)."),
        "",
        f"Runtime: {r['runtime_seconds']} s. Regenerate with `PYTHONPATH=apps/api:. python -m ml.anomaly_benchmark`.",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    report = run()
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "anomaly_benchmark.json").write_text(json.dumps(report, indent=2) + "\n")
    (REPORTS / "anomaly_benchmark.md").write_text(to_markdown(report))
    print(to_markdown(report))
