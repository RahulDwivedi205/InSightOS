"""In production the API refuses to serve with a database role that bypasses row-level security."""

from app.main import create_app
from tests.conftest import settings_for_tests


def test_production_api_refuses_to_serve_when_its_role_bypasses_rls(monkeypatch):
    from fastapi.testclient import TestClient

    from app.db import rls_guard

    monkeypatch.setattr("app.main.get_settings", lambda: settings_for_tests(api_env="production"))
    monkeypatch.setattr(rls_guard, "_verdict", True)
    client = TestClient(create_app())
    blocked = client.get("/api/v1/auth/me")
    assert blocked.status_code == 503 and blocked.json()["code"] == "tenant_isolation_off"
    assert client.get("/api/v1/health").status_code == 200  # probes still answer

    monkeypatch.setattr(rls_guard, "_verdict", False)
    assert client.get("/api/v1/auth/me").status_code == 401  # normal behaviour: not signed in


def test_ready_reports_tenant_isolation(api, monkeypatch):
    from app.db import rls_guard

    monkeypatch.setattr(rls_guard, "_verdict", True)
    body = api.get("/api/v1/ready").json()
    assert body["checks"]["tenant_isolation"] == "bypassed"
