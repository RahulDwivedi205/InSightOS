from datetime import timedelta
from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Anomaly, DailyMetric, Store

LOOKBACK_DAYS = 84  # 12 weeks
MIN_SAME_WEEKDAY_SAMPLES = 3
MIN_MAD_SCALE = 1.0


def detect_store_anomalies(db: Session, store: Store) -> list[Anomaly]:
    """Detect daily net_sales_minor and units anomalies using same-weekday median/MAD."""
    rows = (
        db.execute(
            select(DailyMetric)
            .where(
                DailyMetric.store_id == store.id,
                DailyMetric.data_version == store.data_version,
                DailyMetric.scope_type == "store",
                DailyMetric.scope_key == "all",
                DailyMetric.coverage_status == "complete",
            )
            .order_by(DailyMetric.date.asc())
        )
        .scalars()
        .all()
    )

    if len(rows) < 14:
        return []

    # Preload existing alerts to suppress duplicates per (store, metric, scope, event_date)
    existing_keys = {
        (a.metric, a.scope_type, a.scope_key, a.event_date)
        for a in db.execute(select(Anomaly).where(Anomaly.store_id == store.id)).scalars().all()
    }

    # Preload SKU-level breakdown for top contributor explanation
    sku_rows = (
        db.execute(
            select(DailyMetric).where(
                DailyMetric.store_id == store.id,
                DailyMetric.data_version == store.data_version,
                DailyMetric.scope_type == "sku",
            )
        )
        .scalars()
        .all()
    )
    skus_by_date: dict = {}
    for sr in sku_rows:
        skus_by_date.setdefault(sr.date, []).append(sr)

    created: list[Anomaly] = []

    for idx, row in enumerate(rows):
        window_start = row.date - timedelta(days=LOOKBACK_DAYS)
        same_wd_history = [
            r
            for r in rows[:idx]
            if r.date >= window_start and r.date.weekday() == row.date.weekday()
        ]
        if len(same_wd_history) < MIN_SAME_WEEKDAY_SAMPLES:
            continue

        for metric_name, obs_val, hist_vals in (
            (
                "net_sales_minor",
                float(row.gross_minor - row.discount_minor - row.refunded_minor),
                [float(h.gross_minor - h.discount_minor - h.refunded_minor) for h in same_wd_history],
            ),
            (
                "units",
                float(row.units),
                [float(h.units) for h in same_wd_history],
            ),
        ):
            key = (metric_name, "store", "all", row.date)
            if key in existing_keys:
                continue

            med = float(median(hist_vals))
            abs_devs = [abs(v - med) for v in hist_vals]
            mad = float(median(abs_devs))
            scale = max(1.4826 * mad, max(abs(med) * 0.10, MIN_MAD_SCALE))
            robust_z = (obs_val - med) / scale

            if abs(robust_z) < 3.0:
                continue

            # Materiality check: ignore tiny absolute deviations
            if metric_name == "units" and abs(obs_val - med) < 3:
                continue
            if metric_name == "net_sales_minor" and abs(obs_val - med) < 1000:
                continue

            severity = "high" if abs(robust_z) >= 5.0 else ("medium" if abs(robust_z) >= 3.8 else "low")
            direction = "spike" if obs_val > med else "drop"
            pct_dev = ((obs_val - med) / med * 100.0) if med != 0 else None

            day_skus = sorted(
                skus_by_date.get(row.date, []),
                key=lambda s: -(s.gross_minor - s.discount_minor - s.refunded_minor),
            )[:3]
            top_skus = [
                {
                    "sku": s.scope_key,
                    "units": s.units,
                    "net_sales_minor": s.gross_minor - s.discount_minor - s.refunded_minor,
                }
                for s in day_skus
            ]

            anomaly = Anomaly(
                workspace_id=store.workspace_id,
                store_id=store.id,
                run_id=None,
                event_date=row.date,
                scope_type="store",
                scope_key="all",
                metric=metric_name,
                observed=round(obs_val, 2),
                expected=round(med, 2),
                score=round(abs(robust_z), 2),
                severity=severity,
                status="open",
                evidence={
                    "rule": "same_weekday_median_mad",
                    "direction": direction,
                    "deviation_pct": round(pct_dev, 2) if pct_dev is not None else None,
                    "lookback_samples": len(same_wd_history),
                    "mad": round(mad, 2),
                    "top_contributors": top_skus,
                    "note": "Statistical deviation from trailing same-weekday baseline; not a causal diagnosis.",
                },
            )
            db.add(anomaly)
            existing_keys.add(key)
            created.append(anomaly)

    db.commit()
    for a in created:
        db.refresh(a)
    return created
