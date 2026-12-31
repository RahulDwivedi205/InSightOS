"""ML pipeline guarantees (PRD 7): no leakage, recursive horizons, locked test, gate, calibration,
artifact integrity, sparse fallbacks, and anomaly labeling."""

from datetime import date, timedelta
from pathlib import Path
from uuid import UUID

import numpy as np
import pytest
from sqlalchemy import select

from app.ml import config
from app.ml import config as ml_config
from app.ml.artifacts import ArtifactError, _path, load_model
from app.ml.forecasters import BASELINES, PooledXGB, fit_xgb
from app.ml.panel import build_panel, features_at, training_rows
from app.ml.selection import CHALLENGER, make_split, select_models
from app.models import Anomaly, DailyMetric, ModelRun, Product, Store
from tests.conftest import make_token

HEADERS = {"Authorization": f"Bearer {make_token('ml-owner')}"}
START = date(2025, 12, 1)
WEEKLY = np.array([0.8, 0.9, 1.0, 1.0, 1.1, 1.5, 1.3])


def _poisson_series(n: int, base: float, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    days = [START + timedelta(i) for i in range(n)]
    lam = np.array([base * WEEKLY[d.weekday()] * (1 + 0.2 * np.sin(2 * np.pi * i / 365)) for i, d in enumerate(days)])
    return rng.poisson(lam).astype(float)


def _panel(n=200, skus=6, seed=1):
    series, cat = {}, np.zeros(n)
    for k in range(skus):
        y = _poisson_series(n, 3 + 2 * k, seed + k)
        series[("sku", f"S{k}")] = [(START + timedelta(i), v) for i, v in enumerate(y)]
        cat += y
    series[("category", "C")] = [(START + timedelta(i), v) for i, v in enumerate(cat)]
    series[("store", "all")] = [(START + timedelta(i), v) for i, v in enumerate(cat)]
    return build_panel(series)


# --- Forecasting: leakage and protocol ------------------------------------------------------


def test_features_never_read_target_day_or_later():
    p = _panel()
    rows = np.arange(len(p.keys))
    t = 120
    X1, s1, v1 = features_at(p.values, t, p.date_at(t), p.levels(rows))
    tampered = p.values.copy()
    tampered[:, t:] = 9999.0
    X2, s2, v2 = features_at(tampered, t, p.date_at(t), p.levels(rows))
    assert np.array_equal(X1, X2, equal_nan=True) and np.array_equal(s1, s2) and np.array_equal(v1, v2)


def test_forecasts_ignore_actuals_after_origin():
    """Recursive horizons feed back predictions: changing future actuals changes nothing."""
    p = _panel()
    rows = np.arange(len(p.keys))
    origin = 150
    train = training_rows(p, rows)
    model = fit_xgb(train, train.col < origin)
    candidates = (*BASELINES, PooledXGB(model))
    before = {c.name: c.forecast(p, rows, origin, 30) for c in candidates}
    p.values[:, origin:] = 0.0
    for c in candidates:
        assert np.array_equal(before[c.name], c.forecast(p, rows, origin, 30)), c.name
        assert (before[c.name] >= 0).all()


def test_split_locks_latest_twenty_percent():
    s = make_split(365)
    assert s.test_start == 365 - 73
    assert all(o < s.test_start for o in s.validation_origins)
    assert s.test_origins[0] == s.test_start
    assert make_split(100).test_start == 100 - config.MIN_TEST_DAYS


def test_gate_is_consistent_with_reported_metrics():
    r = select_models(_panel(n=300)).report
    assert r["portfolio"]["eligible_series"] == 8
    for level, e in r["levels"].items():
        base = e["candidates"][e["strongest_baseline"]]["wape"]
        chal = e["candidates"][CHALLENGER]
        should = (
            1 - chal["wape"] / base >= config.GATE_MIN_RELATIVE_WAPE_GAIN
            and abs(chal["bias"]) <= config.GATE_MAX_ABS_BIAS
        )
        assert e["promoted"] is should, level
        assert e["champion"] == (CHALLENGER if should else e["strongest_baseline"])
        if e["calibrated"]:
            lo, hi = config.COVERAGE_ACCEPT
            assert lo <= e["test_coverage"] <= hi


def test_challenger_not_promoted_when_baseline_is_already_perfect():
    """A pure weekly pattern is solved exactly by seasonal naive: nothing can beat it by 10%."""
    n = 200
    y = [float(10 + 5 * ((START + timedelta(i)).weekday() >= 5)) for i in range(n)]
    p = build_panel({("store", "all"): [(START + timedelta(i), v) for i, v in enumerate(y)]})
    e = select_models(p).report["levels"]["store"]
    assert e["strongest_baseline"] == "seasonal_naive"
    assert e["promoted"] is False and e["champion"] == "seasonal_naive"


# --- Forecasting through the API ----------------------------------------------------------


@pytest.fixture()
def client(api, admin_sessions):
    return api, admin_sessions


def _store(c) -> str:
    ws = c.post("/api/v1/workspaces", json={"name": "ML"}, headers=HEADERS).json()["id"]
    return c.post(
        "/api/v1/stores",
        json={"workspace_id": ws, "name": "S", "currency": "INR", "timezone": "Asia/Kolkata"},
        headers=HEADERS,
    ).json()["id"]


def _seed(sf, store_id: str, days: int, sparse_sku: bool = False) -> None:
    """Store, one category and four SKUs with noisy weekly demand; optionally one sparse SKU."""
    with sf() as db:
        store = db.get(Store, UUID(store_id))
        store.data_version = 1
        skus = {f"SKU-{k}": _poisson_series(days, 4 + 3 * k, 10 + k) for k in range(4)}
        if sparse_sku:
            sparse = np.zeros(days)
            sparse[-40::5] = 1.0  # 8 sales in the last 40 days: ineligible
            skus["SKU-RARE"] = sparse
        cat = sum(skus.values())
        for sku in skus:
            db.add(Product(workspace_id=store.workspace_id, store_id=store.id, sku=sku, name=sku, category="Mugs"))
        for i in range(days):
            d = START + timedelta(i)
            rows = [("store", "all", cat[i]), ("category", "Mugs", cat[i])]
            rows += [("sku", k, v[i]) for k, v in skus.items() if v[i] > 0 or not k.endswith("RARE")]
            for scope_type, key, units in rows:
                if scope_type == "sku" and key == "SKU-RARE" and i < days - 40:
                    continue
                db.add(DailyMetric(
                    workspace_id=store.workspace_id, store_id=store.id, date=d, scope_type=scope_type,
                    scope_key=key, gross_minor=int(units) * 10000, units=int(units),
                    order_count=max(1, int(units) // 2), data_version=1,
                ))
        db.commit()


def _forecast(c, store_id, scope_type="store", scope_key="all", horizon=30):
    job = c.post(
        f"/api/v1/stores/{store_id}/forecast-runs",
        json={"horizon_days": horizon, "scope_type": scope_type, "scope_key": scope_key},
        headers=HEADERS,
    ).json()
    assert job["status"] == "succeeded", job
    return c.get(
        f"/api/v1/stores/{store_id}/forecasts?scope_type={scope_type}&scope_key={scope_key}",
        headers=HEADERS,
    ).json()


def test_eligible_forecast_reports_benchmark_and_reuses_selection(client):
    c, sf = client
    store_id = _store(c)
    _seed(sf, store_id, days=365)
    body = _forecast(c, store_id)
    m = body["metrics"]
    assert m["eligible"] is True and body["version"] == config.PIPELINE_VERSION
    assert body["algorithm"] in (CHALLENGER, "last_value", "seasonal_naive", "mean_7", "seasonal_mean_4", "ets_weekly")
    assert m["benchmark"]["test_start"] and m["benchmark"]["strongest_baseline"]
    assert len(body["points"]) == 30
    for pt in body["points"]:
        if m["calibrated_80_interval"]:
            assert pt["lower_units"] <= pt["point_units"] <= pt["upper_units"]
        else:
            assert pt["lower_units"] is None

    _forecast(c, store_id, "sku", "SKU-1", 7)  # another scope, same data version
    with sf() as db:
        selections = db.execute(
            select(ModelRun).where(ModelRun.task == "forecast_selection")
        ).scalars().all()
        assert len(selections) == 1  # refit only when the data changes
        sel = selections[0]
        if sel.artifact_key:
            assert len(sel.metrics["artifact"]["sha256"]) == 64


def test_tampered_artifact_is_refused(client, monkeypatch):
    # The ETS baseline usually wins on this data; open the gate so the XGBoost path is exercised.
    monkeypatch.setattr(ml_config, "GATE_MIN_RELATIVE_WAPE_GAIN", -100.0)
    monkeypatch.setattr(ml_config, "GATE_MAX_ABS_BIAS", 100.0)
    c, sf = client
    store_id = _store(c)
    _seed(sf, store_id, days=365)
    body = _forecast(c, store_id)
    assert body["algorithm"] == CHALLENGER  # served from the saved, checksummed artifact
    with sf() as db:
        sel = db.execute(select(ModelRun).where(ModelRun.task == "forecast_selection")).scalar_one()
        key, sha = sel.artifact_key, sel.metrics["artifact"]["sha256"]
    path = _path(key)
    path.write_bytes(path.read_bytes() + b"tampered")
    with pytest.raises(ArtifactError, match="checksum"):
        load_model(key, sha)


def test_artifact_keys_cannot_escape_the_model_store():
    with pytest.raises(ArtifactError):
        _path("models/../../etc/passwd")


def test_sparse_sku_uses_category_share_fallback(client):
    c, sf = client
    store_id = _store(c)
    _seed(sf, store_id, days=200, sparse_sku=True)
    body = _forecast(c, store_id, "sku", "SKU-RARE", 14)
    m = body["metrics"]
    assert body["algorithm"] == "category_share_fallback"
    assert m["eligible"] is False and m["fallback"]["category"] == "Mugs"
    assert 0 < m["fallback"]["sku_share_28d"] < 0.1
    assert all(p["lower_units"] is None for p in body["points"])  # no band for a fallback
    cat = _forecast(c, store_id, "category", "Mugs", 14)
    share = m["fallback"]["sku_share_28d"]
    for sku_pt, cat_pt in zip(body["points"], cat["points"]):
        assert sku_pt["point_units"] == pytest.approx(cat_pt["point_units"] * share, abs=0.02)


def test_cold_start_shows_insufficient_data_only_for_its_scope(client):
    c, sf = client
    store_id = _store(c)
    _seed(sf, store_id, days=120, sparse_sku=True)
    store_fc = _forecast(c, store_id)
    with sf() as db:  # a SKU with only a few days of history
        store = db.get(Store, UUID(store_id))
        for i in range(5):
            db.add(DailyMetric(
                workspace_id=store.workspace_id, store_id=store.id, date=START + timedelta(115 + i),
                scope_type="sku", scope_key="SKU-NEW", units=2, gross_minor=100, order_count=1, data_version=1,
            ))
        db.commit()
    new = _forecast(c, store_id, "sku", "SKU-NEW", 7)
    assert new["algorithm"] == "insufficient_data" and new["points"] == []
    again = c.get(f"/api/v1/stores/{store_id}/forecasts", headers=HEADERS).json()
    assert again["run_id"] == store_fc["run_id"]  # the newer SKU run does not hide the store's


# --- Anomalies ------------------------------------------------------------------------------


def _seed_anomaly_store(sf, store_id: str, days: int, spikes: dict[int, float], category_spike: int | None):
    with sf() as db:
        store = db.get(Store, UUID(store_id))
        store.data_version = 1
        rng = np.random.default_rng(3)
        for i in range(days):
            d = START + timedelta(i)
            cats = {
                "Mugs": int(rng.poisson(40 * WEEKLY[d.weekday()])),
                "Tea": int(rng.poisson(30 * WEEKLY[d.weekday()])),
                "Rare": int(rng.random() < 0.6),  # ~1 order a day: too thin to judge
            }
            cats = {k: int(v * spikes.get(i, 1.0)) for k, v in cats.items()}
            if category_spike == i:
                cats["Tea"] *= 4
            if i == days - 20:
                cats["Rare"] = 0
            total = sum(cats.values())
            for scope_type, key, units in [("store", "all", total), *[("category", k, v) for k, v in cats.items()]]:
                db.add(DailyMetric(
                    workspace_id=store.workspace_id, store_id=store.id, date=d, scope_type=scope_type,
                    scope_key=key, gross_minor=units * 50000, units=units,
                    order_count=max(units // 2, 1 if units else 0), data_version=1,
                ))
        db.commit()


def test_anomalies_label_backfill_and_find_category_events(client):
    c, sf = client
    store_id = _store(c)
    days = 150
    _seed_anomaly_store(sf, store_id, days, spikes={60: 3.0, days - 2: 3.0}, category_spike=days - 4)
    job = c.post(f"/api/v1/stores/{store_id}/anomalies/detect", headers=HEADERS).json()
    assert job["status"] == "succeeded"
    items = c.get(f"/api/v1/stores/{store_id}/anomalies", headers=HEADERS).json()["items"]
    found = {(a["scope_type"], a["scope_key"], a["event_date"]): a for a in items}

    old = START + timedelta(60)
    recent = START + timedelta(days - 2)
    tea = START + timedelta(days - 4)
    assert found[("store", "all", old.isoformat())]["is_backfill"] is True
    assert found[("store", "all", recent.isoformat())]["is_backfill"] is False
    assert found[("category", "Tea", tea.isoformat())]["is_backfill"] is False
    assert not any(k[1] == "Rare" for k in found)  # thin data never alerts
    assert job["result"]["detected_count"] == sum(1 for a in items if not a["is_backfill"])
    assert job["result"]["backfill_count"] == sum(1 for a in items if a["is_backfill"])
    ev = found[("category", "Tea", tea.isoformat())]["evidence"]
    assert ev["direction"] == "spike" and ev["detector"] == config.DETECTOR

    fresh_only = c.get(
        f"/api/v1/stores/{store_id}/anomalies?include_backfill=false", headers=HEADERS
    ).json()["items"]
    assert fresh_only and not any(a["is_backfill"] for a in fresh_only)

    # Re-running finds nothing new (duplicates suppressed per metric, scope and day).
    again = c.post(f"/api/v1/stores/{store_id}/anomalies/detect", headers=HEADERS).json()
    assert again["result"]["detected_count"] == 0 and again["result"]["backfill_count"] == 0
    with sf() as db:
        runs = db.execute(select(ModelRun).where(ModelRun.task == "anomaly_detection")).scalars().all()
        assert len(runs) == 2
        linked = db.execute(select(Anomaly.run_id)).scalars().all()
        assert set(linked) <= {r.id for r in runs}


def test_artifact_dir_is_inside_test_storage():
    assert "insightos-tests-" in str(Path(_path("models/a/b/c.ubj")))


def test_severity_reflects_size_of_move_and_history():
    from app.ml.anomaly import severity

    assert severity(35, 100, 12) == "high"  # -65%
    assert severity(160, 100, 12) == "high"  # +60%
    assert severity(70, 100, 12) == "medium"  # -30%
    assert severity(120, 100, 12) == "low"  # +20%
    assert severity(10, 100, 3) == "low"  # big move, but too little history to escalate
