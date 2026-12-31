"""Customer segmentation, churn, market basket, inventory, rate monitors, insights and the
model-performance API, on a generated store imported through the real CSV importer. Statistical
helpers are checked against scikit-learn (dev extra only; production code never imports it)."""

from __future__ import annotations

import math
from dataclasses import replace
from datetime import date
from uuid import UUID

import numpy as np
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.demo_data.generator import generate, write_csvs
from app.ml import basket, customers, inventory, rate_monitor
from app.models import Anomaly, Base, CustomerScore, Import, ModelRun, Store, Workspace
from app.services import insights, intelligence
from app.services.analytics.facts import clear_cache, get_facts
from app.services.anomalies.detector import detect_rate_anomalies
from app.services.ingestion.committer import commit_staged_import
from app.services.ingestion.validator import validate_import_files
from tests.conftest import bearer

END = date(2026, 12, 27)


def _import(db: Session, store: Store, files) -> None:
    imp = Import(workspace_id=store.workspace_id, store_id=store.id, storage_key="x", sha256="0" * 64,
                 status="processing", mapping={}, counts={})
    db.add(imp)
    db.commit()
    staged = validate_import_files(files, store_currency="INR")
    assert not staged.errors, staged.errors[:3]
    commit_staged_import(db, imp, store, staged)
    clear_cache()


@pytest.fixture(scope="module")
def store_data(tmp_path_factory):
    data = generate(seed=11, end=END, days=420, customers=2500, target_orders=17000)
    return data, write_csvs(data, tmp_path_factory.mktemp("intel"))


@pytest.fixture(scope="module")
def demo(store_data):
    data, files = store_data
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    event.listen(engine, "connect", lambda c, _r: c.execute("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(engine)
    db = Session(engine, autoflush=False)
    ws = Workspace(name="intel")
    db.add(ws)
    db.flush()
    store = Store(workspace_id=ws.id, name="Intel", currency="INR", timezone="Asia/Kolkata")
    db.add(store)
    db.commit()
    _import(db, store, files)
    f = get_facts(db, store)
    yield db, store, data, f, intelligence.as_of_day(f)
    db.close()


# ------------------------------------------------------------- statistics vs scikit-learn ------

def test_metrics_match_scikit_learn():
    sk = pytest.importorskip("sklearn.metrics")
    rng = np.random.default_rng(0)
    y = (rng.random(500) < 0.3).astype(float)
    p = np.clip(y * 0.3 + rng.random(500) * 0.7, 0, 1)
    assert customers.roc_auc(y, p) == pytest.approx(sk.roc_auc_score(y, p), abs=1e-4)
    assert customers.pr_auc(y, p) == pytest.approx(sk.average_precision_score(y, p), abs=1e-4)
    a = rng.integers(0, 4, 300)
    b = np.where(rng.random(300) < 0.7, a, rng.integers(0, 4, 300))
    assert customers.adjusted_rand(a, b) == pytest.approx(sk.adjusted_rand_score(a, b), abs=1e-4)
    X = np.vstack([rng.normal(c, 0.5, size=(80, 2)) for c in (0, 3, 6)])
    labels = np.repeat([0, 1, 2], 80)
    assert customers.silhouette(X, labels, np.random.default_rng(0), sample=10_000) == pytest.approx(
        sk.silhouette_score(X, labels), abs=1e-3)
    assert customers.davies_bouldin(X, labels) == pytest.approx(sk.davies_bouldin_score(X, labels), abs=1e-3)


def test_logistic_regression_matches_scikit_learn():
    lm = pytest.importorskip("sklearn.linear_model")
    rng = np.random.default_rng(1)
    X = rng.normal(size=(600, len(customers.FEATURES)))
    y = (rng.random(600) < 1 / (1 + np.exp(-(X[:, 0] - 0.5 * X[:, 3])))).astype(float)
    ours = customers.LogisticModel().fit(X, y, l2=1.0)
    Z = (X - ours.mu) / ours.sd
    ref = lm.LogisticRegression(C=1.0, max_iter=1000).fit(Z, y)  # same L2 strength, unpenalized intercept
    assert np.abs(ours.predict(X) - ref.predict_proba(Z)[:, 1]).max() < 1e-3


def test_kmeans_recovers_separated_clusters():
    rng = np.random.default_rng(2)
    X = np.vstack([rng.normal(c, 0.3, size=(50, 3)) for c in (0, 4, 8)])
    labels, centers, _ = customers.kmeans(X, 3, np.random.default_rng(3))
    assert customers.adjusted_rand(labels, np.repeat([0, 1, 2], 50)) == 1.0
    assert sorted(np.round(centers[:, 0]).tolist()) == [0, 4, 8]


# ------------------------------------------------------------- segmentation and churn ---------

def test_rfm_segments_follow_their_rules(demo):
    _, _, _, f, as_of = demo
    res = customers.segment_customers(f, as_of)
    assert res["available"]
    t, seg = res["table"], res["segments_per_customer"]
    recency = as_of - t.last_day
    assert (seg[(as_of - t.first_day) <= 30] == "new").all()
    assert np.all(recency[seg == "inactive"] > 180)
    assert np.all(t.frequency[seg == "at_risk"] >= 2)
    assert np.all((t.frequency[seg == "loyal"] >= 4) & (recency[seg == "loyal"] <= 60))
    report = res["report"]
    assert sum(s["customers"] for s in report["segments"]) == report["customers"] == t.index.size
    assert report["kmeans"]["chosen_k"] in range(3, 8)
    assert len(res["rfm_codes"][0]) == 3


def test_churn_features_use_no_future_orders(demo):
    _, _, _, f, as_of = demo
    cutoff = as_of - 120
    X_full, _, idx_full = customers.churn_snapshot(f, cutoff, labeled=False)
    hidden = replace(f, o_eligible=f.o_eligible & (f.o_day < cutoff))  # erase everything from cutoff on
    X_past, _, idx_past = customers.churn_snapshot(hidden, cutoff, labeled=False)
    assert np.array_equal(idx_full, idx_past)
    assert np.allclose(X_full, X_past)


def test_churn_split_has_no_look_ahead():
    # Each snapshot's 90-day label window ends no later than the next stage's snapshot date.
    assert min(customers.TRAIN_OFFSETS) - customers.CHURN_HORIZON >= customers.SELECTION_OFFSET
    assert customers.SELECTION_OFFSET - customers.CHURN_HORIZON >= customers.TEST_OFFSET
    assert customers.TEST_OFFSET - customers.CHURN_HORIZON >= 0


def test_churn_models_are_evaluated_and_beat_the_baseline(demo):
    _, _, _, f, as_of = demo
    res = customers.train_churn(f, as_of)
    assert res["available"], res.get("reason")
    report = res["report"]
    names = [mdl["model"] for mdl in report["models"]]
    assert names == ["recency_baseline", "logistic_regression", "random_forest", "xgboost"]
    best = next(mdl for mdl in report["models"] if mdl["model"] == report["champion"])
    base = next(mdl for mdl in report["models"] if mdl["model"] == "recency_baseline")
    assert best["selection"]["pr_auc"] == max(mdl["selection"]["pr_auc"] for mdl in report["models"])
    assert best["test"]["roc_auc"] > base["test"]["roc_auc"]
    for mdl in report["models"]:
        assert 0 <= mdl["test"]["roc_auc"] <= 1 and 0 <= mdl["test"]["brier"] <= 1
    assert all(0 <= p <= 1 for p in res["scores"].values())


# ------------------------------------------------------------- basket and inventory -----------

def test_basket_figures_match_a_direct_count(demo, store_data):
    _, _, data, f, _ = demo
    res = basket.mine_pairs(f)
    assert res["available"] and res["rules"]
    r = res["rules"][0]
    eligible = {o["external_order_id"] for o in data.orders if o["status"] in ("paid", "fulfilled", "completed")}
    items: dict[str, set] = {}
    for ln in data.lines:
        if ln["external_order_id"] in eligible:
            items.setdefault(ln["external_order_id"], set()).add(ln["sku"])
    n = len(items)
    both = sum(1 for s in items.values() if {r["a_sku"], r["b_sku"]} <= s)
    na = sum(1 for s in items.values() if r["a_sku"] in s)
    nb = sum(1 for s in items.values() if r["b_sku"] in s)
    assert r["orders_together"] == both
    assert r["support"] == pytest.approx(both / n, abs=1e-5)
    assert r["confidence_a_to_b"] == pytest.approx(both / na, abs=1e-4)
    assert r["lift"] == pytest.approx(both * n / (na * nb), abs=0.01)
    found = basket.evaluate_against_planted(res["rules"], data.truth.bundle_pairs)
    assert found["recall_at_k"] >= 0.8


def test_basket_p_value_tail():
    assert basket._poisson_tail(0, 3.0) == 1.0
    exact = 1 - sum(math.exp(-3.0) * 3.0 ** k / math.factorial(k) for k in range(5))
    assert basket._poisson_tail(5, 3.0) == pytest.approx(exact, rel=1e-9)


def test_inventory_formulas(demo):
    _, _, _, f, as_of = demo
    inv = inventory.inventory_status(f, as_of)
    assert inv["available"] and inv["items"]
    item = next(i for i in inv["items"] if i["lead_time_days"] and i["mean_daily_units"] > 0)
    j = f.skus.index(item["sku"])
    lm = f.o_eligible[f.l_order] & (f.l_product == j) & (f.o_day[f.l_order] >= as_of - 28)
    daily = np.zeros(28)
    np.add.at(daily, f.o_day[f.l_order[lm]] - (as_of - 28), f.l_qty[lm])
    mu, sd, lead = daily.mean(), daily.std(ddof=1), item["lead_time_days"]
    assert item["mean_daily_units"] == pytest.approx(mu, abs=1e-3)
    assert item["safety_stock"] == pytest.approx(1.645 * sd * math.sqrt(lead), abs=0.06)
    assert item["reorder_point"] == pytest.approx(mu * lead + 1.645 * sd * math.sqrt(lead), abs=0.06)
    assert item["days_of_cover"] == pytest.approx(item["stock_on_hand"] / mu, abs=0.06)
    assert sum(inv["counts"].values()) == len(inv["items"])


# ------------------------------------------------------------- rate monitors ------------------

def test_rate_monitor_finds_the_planted_cancellation_spike(demo):
    _, _, data, f, _ = demo
    label = next(a for a in data.truth.anomalies if a.metric == "cancellation_rate")
    alerts = rate_monitor.detect(f)
    hit = [a for a in alerts if a.metric == "cancellation_rate" and a.event_date.isoformat() == label.date]
    assert hit, [(a.event_date, a.metric) for a in alerts]
    a = hit[0]
    assert a.observed > a.expected and a.evidence["investigation_steps"]
    assert a.evidence["contributors"]["region"]  # where the canceled orders were concentrated


def test_refund_windows_wait_for_refunds_to_arrive(demo):
    _, _, _, f, _ = demo
    last = int(f.o_day.max()) + 1
    for a in rate_monitor.detect(f):
        if a.metric == "refund_rate":
            assert a.day + rate_monitor.REFUND_WINDOW <= last - rate_monitor.REFUND_MATURITY_DAYS


# ------------------------------------------------------------- stored runs and API ------------

@pytest.fixture()
def seeded(api, admin_sessions, store_data):
    _, files = store_data
    owner = bearer("owner-1")
    ws = api.post("/api/v1/workspaces", json={"name": "A"}, headers=owner).json()["id"]
    sid = api.post("/api/v1/stores", json={"workspace_id": ws, "name": "S", "currency": "INR",
                                           "timezone": "Asia/Kolkata"}, headers=owner).json()["id"]
    with admin_sessions() as db:
        store = db.get(Store, UUID(sid))
        _import(db, store, files)
        out = intelligence.refresh_customer_models(db, db.get(Store, UUID(sid)))
        detect_rate_anomalies(db, db.get(Store, UUID(sid)))
    return sid, owner, out


def test_refresh_stores_runs_and_scores(seeded, admin_sessions):
    sid, _, out = seeded
    assert out["customers_scored"] > 1000 and out["basket_rules"] > 0 and "churn_champion" in out
    with admin_sessions() as db:
        tasks = {r.task for r in db.execute(select(ModelRun).where(ModelRun.store_id == UUID(sid))).scalars()}
        assert {"customer_segmentation", "churn_prediction", "market_basket", "anomaly_detection"} <= tasks
        scored = db.execute(select(CustomerScore).where(CustomerScore.store_id == UUID(sid))).scalars().all()
        assert len(scored) == out["customers_scored"]
        assert any(s.churn_probability is not None and s.risk_factors for s in scored)
        assert db.execute(select(Anomaly).where(Anomaly.store_id == UUID(sid),
                                                Anomaly.metric == "cancellation_rate")).first()
        # A second refresh replaces the customer rows instead of piling them up.
        again = intelligence.refresh_customer_models(db, db.get(Store, UUID(sid)))
        count = len(db.execute(select(CustomerScore.id).where(CustomerScore.store_id == UUID(sid))).all())
        assert count == again["customers_scored"]


def test_intelligence_endpoints(api, seeded):
    sid, owner, _ = seeded
    base = f"/api/v1/stores/{sid}"
    seg = api.get(f"{base}/customer-segments", headers=owner).json()
    assert seg["available"] and seg["segmentation"]["segments"] and seg["churn"]["models"]
    assert all("avg_churn_probability" in s for s in seg["segmentation"]["segments"])
    scores = api.get(f"{base}/customer-scores?sort=churn&limit=5", headers=owner).json()
    probs = [i["churn_probability"] for i in scores["items"]]
    assert probs == sorted(probs, reverse=True) and scores["total"] > 1000
    loyal = api.get(f"{base}/customer-scores?segment=loyal&limit=100", headers=owner).json()
    assert all(i["segment"] == "loyal" for i in loyal["items"])
    assert api.get(f"{base}/customer-scores?segment=nope", headers=owner).status_code == 422
    rules = api.get(f"{base}/basket-rules?limit=5", headers=owner).json()
    assert rules["available"] and len(rules["rules"]) <= 5 and rules["rules"][0]["lift"] > 1
    inv = api.get(f"{base}/inventory?status=reorder_now", headers=owner)
    assert inv.status_code == 200 and all(i["status"] == "reorder_now" for i in inv.json()["items"])
    ins = api.get(f"{base}/insights", headers=owner).json()
    assert ins["available"]
    for item in ins["insights"]:
        assert item["title"] and item["evidence"] and item["priority"] in ("high", "medium", "low")
    perf = api.get(f"{base}/model-performance", headers=owner).json()
    assert perf["churn"]["report"]["models"] and perf["segmentation"] and perf["market_basket"]
    assert "rate_monitor" in perf["anomaly_detection"]
    # Tenant isolation: another account sees none of it.
    for path in ("customer-segments", "customer-scores", "basket-rules", "inventory", "insights",
                 "model-performance"):
        assert api.get(f"{base}/{path}", headers=bearer("intruder")).status_code == 404, path
    assert api.post(f"{base}/customer-model-runs", headers=bearer("intruder")).status_code == 404


def test_insights_on_an_empty_store(api, admin_sessions):
    owner = bearer("owner-2")
    ws = api.post("/api/v1/workspaces", json={"name": "B"}, headers=owner).json()["id"]
    sid = api.post("/api/v1/stores", json={"workspace_id": ws, "name": "E", "currency": "INR",
                                           "timezone": "Asia/Kolkata"}, headers=owner).json()["id"]
    body = api.get(f"/api/v1/stores/{sid}/insights", headers=owner).json()
    assert body == {"available": False, "reason": "No eligible orders yet.", "insights": []}
    assert api.get(f"/api/v1/stores/{sid}/customer-segments", headers=owner).json()["available"] is False
    with admin_sessions() as db:
        assert insights.build_insights(db, db.get(Store, UUID(sid)))["available"] is False
