"""Every model on the demo store, scored against the generator's planted labels.

    cd apps/api
    python -m evals.ml_eval          # ~40 s -> docs/evals/ml-demo-store.{json,md}

The demo store (app.demo_data.generator, default seed) is built in an in-memory SQLite database
through the real CSV importer, then each production model runs exactly as the refresh job runs it:

  forecasting        model selection (baselines vs pooled XGBoost) on the store's own series
  anomalies          the net sales / units detector and the rate monitors, against planted events
  segmentation       RFM rules vs K-Means on the same features
  churn              time-based snapshots (labels are what customers actually did next)
  market basket      recovery of the 30 planted bundle pairs
  inventory          status counts from imported stock and lead times

Thresholds were fixed before this script first ran and are not tuned to its labels; a miss is
reported as a miss. The data is synthetic: results show the pipeline works end to end and how
the models behave on known patterns, not their accuracy on a real merchant.
"""

from __future__ import annotations

import json
import platform
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import xgboost
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.demo_data import generator
from app.ml import basket, customers, inventory, rate_monitor
from app.ml.panel import build_panel
from app.ml.selection import select_models
from app.models import Base, Import, Store, Workspace
from app.services.analytics.facts import clear_cache, get_facts
from app.services.anomalies.detector import detect_store_anomalies
from app.services.forecasts.engine import load_store_series
from app.services.ingestion.committer import commit_staged_import
from app.services.ingestion.validator import validate_import_files

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "docs" / "evals"


def build_store(seed: int):
    data = generator.generate(seed=seed)
    folder = Path(tempfile.mkdtemp(prefix="insightos-ml-eval-"))
    files = generator.write_csvs(data, folder)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    event.listen(engine, "connect", lambda c, _r: c.execute("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(engine)
    db = Session(engine, autoflush=False)
    ws = Workspace(name="ml-eval")
    db.add(ws)
    db.flush()
    store = Store(workspace_id=ws.id, name=generator.STORE_NAME, currency=generator.CURRENCY,
                  timezone=generator.TIMEZONE)
    db.add(store)
    db.flush()
    imp = Import(workspace_id=ws.id, store_id=store.id, storage_key="x", sha256="0" * 64,
                 status="processing", mapping={}, counts={})
    db.add(imp)
    db.commit()
    staged = validate_import_files(files, store_currency=generator.CURRENCY)
    if staged.errors:
        sys.exit(f"demo data failed validation: {staged.errors[:3]}")
    commit_staged_import(db, imp, store, staged)
    clear_cache()
    return db, store, data


def _special_days(truth) -> dict[str, str]:
    """Festival and promotion days: real demand shifts in the data, though not planted anomalies."""
    out: dict[str, str] = {}
    start, end = date.fromisoformat(truth.start), date.fromisoformat(truth.end)
    d = start
    while d <= end:
        if generator._festive_lift(d) > 1.0:
            out[d.isoformat()] = "festival"
        d += timedelta(days=1)
    for p in truth.promotions:
        s = date.fromisoformat(p["start"])
        for k in range(p["days"]):
            out.setdefault((s + timedelta(days=k)).isoformat(), "promotion")
    return out


def _by_source(alerts: list[dict]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for a in alerts:
        key = f"{a['detector']} · {a['metric']} · {a['scope_type']}"
        row = out.setdefault(key, {"ordinary": 0, "festival_or_promotion": 0})
        row["ordinary" if a["day_type"] == "ordinary" else "festival_or_promotion"] += 1
    return dict(sorted(out.items()))


def evaluate_anomalies(db, store, f, truth) -> dict:
    baseline = detect_store_anomalies(db, store)
    rates = rate_monitor.detect(f)
    alerts = [{"date": a.event_date.isoformat(), "metric": a.metric, "scope_type": a.scope_type,
               "scope_key": a.scope_key, "detector": "baseline", "score": a.score} for a in baseline]
    alerts += [{"date": a.event_date.isoformat(), "metric": a.metric, "scope_type": a.scope_type,
                "scope_key": a.scope_key, "detector": "rate_monitor", "score": round(abs(a.z), 2),
                "through": a.evidence.get("flagged_through")} for a in rates]

    def matches(label, alert) -> bool:
        d0 = date.fromisoformat(label.date)
        d = date.fromisoformat(alert["date"])
        if label.metric in ("net_sales_minor", "units") and label.scope_type == "store":
            return d == d0 and alert["scope_type"] == "store" and alert["metric"] in (
                "net_sales_minor", "units", "order_count")
        if label.metric == "cancellation_rate":
            return d == d0 and alert["metric"] == "cancellation_rate"
        if label.metric == "refund_rate":
            return alert["metric"] == "refund_rate" and alert["scope_key"] == label.scope_key and \
                d0 - timedelta(days=rate_monitor.REFUND_WINDOW - 1) <= d < d0 + timedelta(days=label.days)
        if label.kind == "stockout":
            return alert["scope_key"] == label.scope_key and d0 <= d < d0 + timedelta(days=label.days)
        return False

    labels = []
    matched_alerts: set[int] = set()
    for label in truth.anomalies:
        hits = [i for i, a in enumerate(alerts) if matches(label, a)]
        matched_alerts.update(hits)
        labels.append({"date": label.date, "kind": label.kind, "metric": label.metric,
                       "scope": f"{label.scope_type} {label.scope_key}", "days": label.days,
                       "detected": bool(hits), "by": sorted({alerts[i]["detector"] for i in hits}),
                       "note": label.note})
    special = _special_days(truth)
    other = [a for i, a in enumerate(alerts) if i not in matched_alerts]
    for a in other:
        a["day_type"] = special.get(a["date"], "ordinary")
    stockout_note = ("Not monitored: the detectors watch store and category totals and store-wide rates; "
                     "a single product's sales stopping is visible in the inventory and product screens, "
                     "not as an alert.")
    for row in labels:
        if row["kind"] == "stockout" and not row["detected"]:
            row["why_missed"] = stockout_note
    return {
        "labels": labels,
        "recall": round(sum(r["detected"] for r in labels) / len(labels), 3),
        "alerts_total": len(alerts),
        "alerts_matching_a_label": len(matched_alerts),
        "unlabeled_alerts": {
            "total": len(other),
            "on_festival_or_promotion_days": sum(1 for a in other if a["day_type"] != "ordinary"),
            "on_ordinary_days": sum(1 for a in other if a["day_type"] == "ordinary"),
            "by_source": _by_source(other),
            "list": other,
        },
    }


def main() -> None:
    started = time.perf_counter()
    db, store, data = build_store(generator.DEFAULT_SEED)
    built = time.perf_counter() - started
    f = get_facts(db, store)
    as_of = int(f.o_day[f.o_eligible].max()) + 1

    t = time.perf_counter()
    sel = select_models(build_panel(load_store_series(db, store)))
    forecast = {name: {"series": e["series"], "champion": e["champion"],
                       "strongest_baseline": e["strongest_baseline"], "gate": e["gate_reasons"],
                       "calibrated": e["calibrated"], "test_coverage": e.get("test_coverage"),
                       "candidates": {c: {k: v.get(k) for k in ("wape", "mae", "rmse", "mase", "bias", "coverage")}
                                      for c, v in e["candidates"].items()}}
                for name, e in sel.report["levels"].items()} if sel else {}
    forecast_s = time.perf_counter() - t

    t = time.perf_counter()
    anomalies = evaluate_anomalies(db, store, f, data.truth)
    anomaly_s = time.perf_counter() - t

    seg = customers.segment_customers(f, as_of)["report"]
    churn = customers.train_churn(f, as_of)
    mined = basket.mine_pairs(f)
    recovery = basket.evaluate_against_planted(mined["rules"], data.truth.bundle_pairs)
    inv = inventory.inventory_status(f, as_of)

    report = {
        "eval": "ml-demo-store",
        "dataset": {"generator": generator.GENERATOR_VERSION, "seed": generator.DEFAULT_SEED,
                    "start": data.truth.start, "end": data.truth.end, "orders": len(data.orders),
                    "lines": len(data.lines), "refunds": len(data.refunds), "products": len(data.products)},
        "environment": {"python": platform.python_version(), "numpy": np.__version__,
                        "xgboost": xgboost.__version__},
        "forecasting": {"levels": forecast, "split": sel.report["split"] if sel else None,
                        "seconds": round(forecast_s, 1)},
        "anomalies": {**anomalies, "seconds": round(anomaly_s, 1)},
        "segmentation": {k: seg[k] for k in ("customers", "segments", "kmeans", "comparison")},
        "churn": churn["report"] if churn["available"] else {"available": False, "reason": churn["reason"]},
        "market_basket": {**mined["report"], "planted_recovery": recovery, "top_rules": mined["rules"][:10]},
        "inventory": {"counts": inv.get("counts"), "missing_lead_time": inv.get("missing_lead_time"),
                      "assumptions": inv.get("assumptions")},
        "runtime": {"build_seconds": round(built, 1), "total_seconds": round(time.perf_counter() - started, 1)},
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "ml-demo-store.json").write_text(json.dumps(report, indent=2, default=str) + "\n")
    (OUT / "ml-demo-store.md").write_text(to_markdown(report))
    print(to_markdown(report))


def _f(v, fmt="{:.3f}") -> str:
    return "—" if v is None else fmt.format(v)


def to_markdown(r: dict) -> str:
    d = r["dataset"]
    lines = [
        "# Models on the demo store",
        "",
        (f"Synthetic store `{d['generator']}` (seed {d['seed']}): {d['start']} to {d['end']}, {d['orders']:,} orders, "
        f"{d['lines']:,} lines, {d['refunds']:,} refunds, {d['products']} products. Built through the real "
        "importer; every model runs as the refresh job runs it. Thresholds were fixed before the first run "
        "and are not tuned to these labels. Synthetic data shows how the models behave on known patterns, "
        "not their accuracy on a real merchant. Regenerate: `cd apps/api && python -m evals.ml_eval`."),
        "",
        "## Forecasting (locked latest 20% of dates, weekly origins, up to 30 days ahead)",
        "",
    ]
    for level in ("store", "category", "sku"):
        e = r["forecasting"]["levels"].get(level)
        if not e:
            continue
        lines += [f"### {level.capitalize()} level ({e['series']} series): champion `{e['champion']}`", "",
                  "| Model | WAPE | MAE | RMSE | MASE | Bias | 80% coverage |", "|---|---|---|---|---|---|---|"]
        for name, c in e["candidates"].items():
            tag = " (champion)" if name == e["champion"] else ""
            lines.append(f"| {name}{tag} | {_f(c['wape'])} | {_f(c['mae'], '{:.2f}')} | {_f(c['rmse'], '{:.2f}')} | "
                         f"{_f(c['mase'])} | {_f(c['bias'], '{:+.3f}')} | {_f(c['coverage'], '{:.1%}')} |")
        lines += ["", f"Gate: {' '.join(e['gate'])}", ""]
    a = r["anomalies"]
    lines += ["## Anomaly detection against planted events", "",
              "| Planted event | Date | Scope | Detected | By |", "|---|---|---|---|---|"]
    for lab in a["labels"]:
        lines.append(f"| {lab['kind']} ({lab['note']}) | {lab['date']}{' +' + str(lab['days'] - 1) + 'd' if lab['days'] > 1 else ''} "
                     f"| {lab['scope']} | {'yes' if lab['detected'] else 'no'} | {', '.join(lab['by']) or '—'} |")
    u = a["unlabeled_alerts"]
    lines += ["", (f"Recall on planted events: **{a['recall']:.0%}**. Alerts over the whole history: {a['alerts_total']}, "
              f"of which {a['alerts_matching_a_label']} match a planted event. Of the {u['total']} others, "
              f"{u['on_festival_or_promotion_days']} fall on festival or promotion days (real demand shifts the "
              f"generator put in, but did not label as anomalies) and {u['on_ordinary_days']} on ordinary days."), ""]
    lines += ["| Unlabeled alerts by source | Ordinary days | Festival / promotion days |", "|---|---|---|"]
    for key, row in u["by_source"].items():
        lines.append(f"| {key} | {row['ordinary']} | {row['festival_or_promotion']} |")
    lines += [""]
    for lab in a["labels"]:
        if lab.get("why_missed"):
            lines += [f"- {lab['kind']} on {lab['scope']}: {lab['why_missed']}"]
    lines += [("- A planted refund spike counts as detected only if the product's refund-rate monitor fires "
              "in the event window; it needs at least 5 refunded lines in a 7-day window."), ""]
    s = r["segmentation"]
    c = s["comparison"]
    lines += ["## Customer segmentation", "",
              "| Segment | Customers | Median recency (days) | Median orders | Share of revenue |", "|---|---|---|---|---|"]
    for row in s["segments"]:
        lines.append(f"| {row['label']} | {row['customers']:,} | {row['median_recency_days']} | "
                     f"{row['median_frequency']:g} | {row['share_of_revenue']:.1%} |")
    lines += ["", (f"K-Means (k={s['kmeans']['chosen_k']} by silhouette) on standardized log RFM: silhouette "
              f"{c['kmeans_silhouette']}, Davies-Bouldin {c['kmeans_davies_bouldin']}. Rule segments on the same "
              f"features: silhouette {c['rules_silhouette']}, Davies-Bouldin {c['rules_davies_bouldin']}; agreement "
              f"(adjusted Rand) {c['adjusted_rand_index']}. {c['why']}"), ""]
    ch = r["churn"]
    if ch.get("models"):
        lines += ["## Churn prediction", "", ch["definition"], "", ch["validation"], "",
                  f"Rows: {ch['rows']}; churn rate on the test snapshot {ch['churn_rate']['test']:.1%}.", "",
                  "| Model | Selection PR-AUC | Test ROC-AUC | Test PR-AUC | Precision | Recall | F1 | Brier | Fit (s) |",
                  "|---|---|---|---|---|---|---|---|---|"]
        for m_ in ch["models"]:
            tag = " (champion)" if m_["model"] == ch["champion"] else ""
            t_ = m_["test"]
            lines.append(f"| {m_['model']}{tag} | {_f(m_['selection']['pr_auc'])} | {_f(t_['roc_auc'])} | "
                         f"{_f(t_['pr_auc'])} | {_f(t_['precision'])} | {_f(t_['recall'])} | {_f(t_['f1'])} | "
                         f"{_f(t_['brier'])} | {m_['fit_seconds']} |")
        lines += ["", (f"{ch['champion_rule']} Precision, recall and F1 use the threshold that maximized F1 on "
                  "the selection snapshot. The churn rate is high because most customers of a store buy once; "
                  "PR-AUC should be read against that base rate."), ""]
    b = r["market_basket"]
    p = b["planted_recovery"]
    lines += ["## Market basket", "",
              (f"{b['transactions']:,} orders ({b['multi_item_transactions']:,} with 2+ products), "
              f"{b['candidate_pairs']:,} candidate pairs, {b['significant_pairs']} significant (lift > 1, "
              f"p < {b['thresholds']['max_p_value']}, ≥ {b['thresholds']['min_pair_orders']} joint orders). "
              f"Planted bundles recovered in the top {p['top_k']}: **{p['recovered_in_top_k']}/{p['planted']}** "
              f"(precision@{p['top_k']} {p['precision_at_k']:.2f})."), ""]
    inv = r["inventory"]
    if inv["counts"]:
        lines += ["## Inventory", "", " · ".join(f"{k.replace('_', ' ')}: {v}" for k, v in inv["counts"].items()), ""]
    rt = r["runtime"]
    lines += [f"Runtime: {rt['total_seconds']} s (store build {rt['build_seconds']} s).", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    main()
