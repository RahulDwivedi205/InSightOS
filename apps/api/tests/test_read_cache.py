"""Cached analytics reads: ETag/304 for clients, a server cache keyed by data_version, and
paged lists for imports, jobs and alerts."""

import pytest

from app.core.config import get_settings
from app.services import read_cache
from tests.conftest import bearer, settings_for_tests

OWNER = bearer("owner-1", "owner@example.com")
RANGE = "start=2026-12-01&end=2026-12-03"


@pytest.fixture()
def store(api):
    from app.main import app

    app.dependency_overrides[get_settings] = lambda: settings_for_tests(
        read_cache_ttl_seconds=600, redis_url="redis://127.0.0.1:1/0", jobs_inline=True
    )
    read_cache.get_read_cache.cache_clear()  # fresh, Redis-less (memory) cache per test
    ws = api.post("/api/v1/workspaces", json={"name": "C"}, headers=OWNER).json()["id"]
    store = api.post(
        "/api/v1/stores",
        json={"workspace_id": ws, "name": "S", "currency": "INR", "timezone": "Asia/Kolkata"},
        headers=OWNER,
    ).json()
    demo = api.post(f"/api/v1/stores/{store['id']}/demo-import", headers=OWNER)
    assert demo.status_code == 201
    return {**store, "import_id": demo.json()["id"]}


@pytest.mark.parametrize("path", ["kpis", "timeseries", "products/rank"])
def test_second_read_is_served_from_cache(api, store, path):
    url = f"/api/v1/stores/{store['id']}/{path}?{RANGE}"
    first, second = api.get(url, headers=OWNER), api.get(url, headers=OWNER)
    assert first.status_code == second.status_code == 200
    assert (first.headers["X-Cache"], second.headers["X-Cache"]) == ("MISS", "HIT")
    body1, body2 = first.json(), second.json()
    assert body1.pop("request_id") != body2.pop("request_id")  # fresh per response
    assert body1 == body2


def test_different_queries_are_cached_separately(api, store):
    base = f"/api/v1/stores/{store['id']}/kpis"
    api.get(f"{base}?{RANGE}", headers=OWNER)
    other = api.get(f"{base}?start=2026-12-01&end=2026-12-02", headers=OWNER)
    assert other.headers["X-Cache"] == "MISS"


def test_etag_gives_304_until_the_data_changes(api, store):
    url = f"/api/v1/stores/{store['id']}/kpis?{RANGE}"
    etag = api.get(url, headers=OWNER).headers["ETag"]
    assert api.get(url, headers={**OWNER, "If-None-Match": etag}).status_code == 304

    # Deleting the import bumps data_version: the old ETag and cache entry no longer apply.
    assert api.delete(f"/api/v1/imports/{store['import_id']}", headers=OWNER).status_code == 200
    fresh = api.get(url, headers={**OWNER, "If-None-Match": etag})
    assert fresh.status_code == 200 and fresh.headers["X-Cache"] == "MISS"
    assert fresh.headers["ETag"] != etag
    assert fresh.json()["data_version"] == 2


def test_cache_never_crosses_tenants(api, store):
    url = f"/api/v1/stores/{store['id']}/kpis?{RANGE}"
    api.get(url, headers=OWNER)  # warm the cache
    assert api.get(url, headers=bearer("stranger")).status_code == 404


def test_imports_jobs_and_alerts_are_paged(api, store):
    sid = store["id"]
    for path in ("imports", "jobs", "anomalies", "chat/sessions"):
        page = api.get(f"/api/v1/stores/{sid}/{path}?limit=1", headers=OWNER)
        assert page.status_code == 200, path
        assert set(page.json()) == {"items", "next_cursor"}, path

    api.post(f"/api/v1/stores/{sid}/anomalies/detect", headers=OWNER)
    api.post(f"/api/v1/stores/{sid}/forecast-runs", json={"horizon_days": 7}, headers=OWNER)
    jobs, cursor = [], None
    while True:
        r = api.get(f"/api/v1/stores/{sid}/jobs?limit=1" + (f"&cursor={cursor}" if cursor else ""), headers=OWNER)
        jobs += r.json()["items"]
        cursor = r.json()["next_cursor"]
        if not cursor:
            break
    assert len(jobs) == len({j["id"] for j in jobs}) >= 3  # refresh, anomaly, forecast
