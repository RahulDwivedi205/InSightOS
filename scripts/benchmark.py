"""Load benchmark against a running InsightOS API + worker (PRD §14 and week 7: record benchmark
targets on the 100k-line reference dataset).

    python scripts/generate_demo.py --out data/raw/synthetic_100k --orders 50000 --days 365
    python scripts/benchmark.py --api http://localhost:8000/api/v1 --data data/raw/synthetic_100k \
        --out docs/benchmarks/latest.json

Measures, over HTTP like the web app:
  import ready      upload 4 CSVs + validate job + commit job      target ≤ 5 min
  dashboard API     kpis, timeseries, product rank (p50/p95)      target p95 ≤ 2 s
  concurrent reads  10 clients loading the dashboard at once      target p95 ≤ 2 s
  export            filtered CSV download
  forecast job      30-day store forecast (train + predict)        target ≤ 10 min
  anomaly scan      detection job
  analyst           representative questions (p50/p95)           target p95 ≤ 12 s
  delete import     FR-08 removal of the whole import
Uses only the standard library plus httpx (installed with the API).

The analyst section asks 18 questions in a row, past the default per-user limit (10 a minute):
start the API under test with ANALYST_QUESTIONS_PER_MINUTE=1000 ANALYST_QUESTIONS_PER_HOUR=10000.
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import httpx

KINDS = ("orders", "order_items", "products", "refunds")
TARGETS = {"import_ready_s": 300, "dashboard_p95_s": 2.0, "forecast_s": 600, "chat_p95_s": 12.0}
QUESTIONS = [
    "What were net sales last week?",
    "Why did net sales change last week?",
    "What are my top products this month?",
    "Show the daily sales trend for the last 30 days",
    "What is the forecast for the next 7 days?",
    "Were there any unusual sales days?",
]


def pct(values: list[float], q: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return float("nan")
    k = (len(ordered) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def summary(values: list[float]) -> dict[str, float]:
    return {
        "n": len(values),
        "p50_s": round(statistics.median(values), 4),
        "p95_s": round(pct(values, 0.95), 4),
        "max_s": round(max(values), 4),
    }


class Client:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.http = httpx.Client(timeout=120)
        self.token = ""

    def call(self, method: str, path: str, **kwargs) -> httpx.Response:
        headers = kwargs.pop("headers", {})
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        res = self.http.request(method, self.base + path, headers=headers, **kwargs)
        if res.status_code >= 400:
            raise RuntimeError(f"{method} {path} -> {res.status_code}: {res.text[:300]}")
        return res

    def json(self, method: str, path: str, **kwargs) -> dict:
        return self.call(method, path, **kwargs).json()

    def wait_job(self, job: dict, limit_s: float = 1800) -> dict:
        start = time.perf_counter()
        while job["status"] not in ("succeeded", "failed", "canceled"):
            if time.perf_counter() - start > limit_s:
                raise RuntimeError(f"job {job['id']} still {job['status']} after {limit_s}s")
            time.sleep(0.5)
            job = self.json("GET", f"/jobs/{job['id']}")
        if job["status"] != "succeeded":
            raise RuntimeError(f"job {job['id']} {job['status']}: {job.get('error')}")
        return job


def expected_totals(data: Path) -> dict[str, int]:
    """Totals straight from the CSVs, using docs/metric-dictionary.md, to reconcile against the API."""
    import csv
    from decimal import Decimal

    eligible = {r["external_order_id"] for r in csv.DictReader((data / "orders.csv").open())
                if r["status"] in ("paid", "fulfilled", "completed")}
    gross = discount = units = 0
    for r in csv.DictReader((data / "order_items.csv").open()):
        if r["external_order_id"] in eligible:
            qty = int(r["quantity"])
            gross += int(Decimal(r["unit_price"]) * 100) * qty
            discount += int(Decimal(r["line_discount"]) * 100)
            units += qty
    refunded = sum(int(Decimal(r["amount"]) * 100) for r in csv.DictReader((data / "refunds.csv").open())
                   if r["external_order_id"] in eligible)
    return {"orders": len(eligible), "units": units, "net_sales_minor": gross - discount - refunded}


def timed(fn) -> tuple[float, object]:
    start = time.perf_counter()
    out = fn()
    return time.perf_counter() - start, out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://localhost:8000/api/v1")
    ap.add_argument("--data", default="data/raw/synthetic_100k")
    ap.add_argument("--out", default="docs/benchmarks/latest.json")
    ap.add_argument("--repeats", type=int, default=30)
    ap.add_argument("--concurrency", type=int, default=10)
    args = ap.parse_args()
    data = Path(args.data)
    lines = sum(1 for _ in (data / "order_items.csv").open()) - 1
    orders = sum(1 for _ in (data / "orders.csv").open()) - 1

    c = Client(args.api)
    email = f"bench+{uuid.uuid4().hex[:8]}@example.com"
    c.token = c.json("POST", "/auth/signup", json={"email": email, "password": "benchmark-pass-1"})["access_token"]
    ws = c.json("POST", "/workspaces", json={"name": "Benchmark"})["id"]
    store = c.json(
        "POST", "/stores",
        json={"workspace_id": ws, "name": "Benchmark", "currency": "INR", "timezone": "Asia/Kolkata"},
    )["id"]
    results: dict = {
        "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "dataset": {"orders": orders, "order_lines": lines, "path": str(data)},
        "machine": {"platform": platform.platform(), "processor": platform.processor() or platform.machine(),
                    "python": platform.python_version()},
        "targets": TARGETS,
    }

    # 1. Import: upload, validate, commit.
    t0 = time.perf_counter()
    imp = c.json("POST", f"/stores/{store}/imports",
                 json={"mode": "upsert", "files": [{"kind": k, "filename": f"{k}.csv"} for k in KINDS]})["id"]
    for kind in KINDS:
        with (data / f"{kind}.csv").open("rb") as fh:
            c.call("POST", f"/imports/{imp}/files/{kind}", files={"file": (f"{kind}.csv", fh, "text/csv")})
    t_upload = time.perf_counter() - t0
    val = c.json("POST", f"/imports/{imp}/validate")
    c.wait_job(val["job"])
    t_validate = time.perf_counter() - t0 - t_upload
    conf = c.json("POST", f"/imports/{imp}/confirm")
    c.wait_job(conf["job"])
    t_total = time.perf_counter() - t0
    results["import"] = {"upload_s": round(t_upload, 2), "validate_s": round(t_validate, 2),
                         "commit_s": round(t_total - t_upload - t_validate, 2), "ready_s": round(t_total, 2)}
    print("import", results["import"], flush=True)

    # The commit queues a store refresh: model selection (XGBoost backtest vs baselines),
    # forecast and anomaly scan. That is the real training cost.
    t_refresh0 = time.perf_counter()
    while True:
        jobs = c.json("GET", f"/stores/{store}/jobs")["items"]
        refresh = [j for j in jobs if j["type"] == "store.refresh"]
        if refresh and refresh[0]["status"] in ("succeeded", "failed", "canceled"):
            break
        if time.perf_counter() - t_refresh0 > 1800:
            raise RuntimeError("store.refresh did not finish")
        time.sleep(0.5)
    job = refresh[0]
    run_s = None
    if job.get("started_at") and job.get("finished_at"):
        run_s = (datetime.fromisoformat(job["finished_at"]) - datetime.fromisoformat(job["started_at"])).total_seconds()
    results["refresh_job"] = {"status": job["status"], "run_s": round(run_s, 2) if run_s is not None else None,
                              "result": job.get("result")}
    print("refresh", results["refresh_job"], flush=True)

    status = c.json("GET", f"/stores/{store}/kpis?start=2000-01-01&end=2100-01-01")
    # Dashboard ranges: last 30 days and the whole year of data.
    end = "2027-09-01"
    ranges = {"30d": ("2027-07-01", "2027-07-31"), "full": ("2026-09-01", end)}
    expected = expected_totals(data)
    got = {k: status["metrics"].get(k) for k in expected}
    results["reconciliation"] = {"expected_from_csv": expected, "api": got, "matches": got == expected}
    print("reconciliation", results["reconciliation"], flush=True)

    def load_dashboard(start: str, stop: str) -> float:
        qs = f"start={start}&end={stop}"
        t = time.perf_counter()
        for path in (f"/stores/{store}/kpis?{qs}", f"/stores/{store}/timeseries?{qs}",
                     f"/stores/{store}/products/rank?{qs}"):
            c.call("GET", path)
        return time.perf_counter() - t

    # 2. Dashboard, one user. Each sample is the three requests the dashboard page makes.
    dash = {}
    for name, (s, e) in ranges.items():
        load_dashboard(s, e)  # warm-up
        dash[name] = summary([load_dashboard(s, e) for _ in range(args.repeats)])
    results["dashboard_sequential"] = dash
    print("dashboard", dash, flush=True)

    # 3. Concurrent readers.
    def one(_):
        local = Client(args.api)
        local.token = c.token
        qs = f"start={ranges['full'][0]}&end={ranges['full'][1]}"
        t = time.perf_counter()
        for path in (f"/stores/{store}/kpis?{qs}", f"/stores/{store}/timeseries?{qs}",
                     f"/stores/{store}/products/rank?{qs}"):
            local.call("GET", path)
        return time.perf_counter() - t

    with ThreadPoolExecutor(args.concurrency) as pool:
        conc = list(pool.map(one, range(args.concurrency * 5)))
    results["dashboard_concurrent"] = {"clients": args.concurrency, **summary(conc)}
    print("concurrent", results["dashboard_concurrent"], flush=True)

    # 4. Export.
    t, res = timed(lambda: c.call("GET", f"/stores/{store}/exports?start={ranges['full'][0]}&end={end}"))
    results["export"] = {"seconds": round(t, 3), "bytes": len(res.content)}

    # 5. Forecast and anomaly jobs.
    t, _ = timed(lambda: c.wait_job(c.json("POST", f"/stores/{store}/forecast-runs",
                                          json={"horizon_days": 30, "scope_type": "store", "scope_key": "all"})))
    results["forecast_job_s"] = round(t, 2)  # reuses the selection the refresh trained
    t, job = timed(lambda: c.wait_job(c.json("POST", f"/stores/{store}/anomalies/detect")))
    results["anomaly_job_s"] = round(t, 2)
    print("jobs", results["forecast_job_s"], results["anomaly_job_s"], flush=True)

    # 6. Analyst.
    session = c.json("POST", f"/stores/{store}/chat/sessions", json={"title": "bench"})["id"]
    times, engines = [], []
    for q in QUESTIONS * 3:
        t, res = timed(lambda q=q: c.json("POST", f"/chat/sessions/{session}/messages", json={"question": q}))
        times.append(t)
        engines.append(res.get("engine", "rules"))
    results["analyst"] = {"engines": sorted(set(engines)), **summary(times)}
    print("analyst", results["analyst"], flush=True)

    # 7. FR-08: delete the import (rebuilds canonical records from other imports: none here).
    t, res = timed(lambda: c.json("DELETE", f"/imports/{imp}"))
    after = c.json("GET", f"/stores/{store}/kpis?start=2000-01-01&end=2100-01-01")["metrics"]
    results["delete_import"] = {"seconds": round(t, 2), "orders_after": after.get("orders")}
    print("delete", results["delete_import"], flush=True)

    results["meets_targets"] = {
        "totals_reconcile": results["reconciliation"]["matches"],
        "import_ready": results["import"]["ready_s"] <= TARGETS["import_ready_s"],
        "dashboard_p95": max(d["p95_s"] for d in dash.values()) <= TARGETS["dashboard_p95_s"]
        and results["dashboard_concurrent"]["p95_s"] <= TARGETS["dashboard_p95_s"],
        "forecast": max(results["forecast_job_s"], results["refresh_job"]["run_s"] or 0)
        <= TARGETS["forecast_s"],
        "chat_p95": results["analyst"]["p95_s"] <= TARGETS["chat_p95_s"],
        "delete_leaves_store_empty": results["delete_import"]["orders_after"] == 0,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps(results["meets_targets"]), f"-> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
