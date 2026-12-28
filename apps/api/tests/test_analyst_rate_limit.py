"""Per-user analyst limits (cost control)."""

from app.core.config import get_settings
from app.main import app
from tests.conftest import make_token, settings_for_tests

HEADERS = {"Authorization": f"Bearer {make_token('rate-user')}"}
OTHER = {"Authorization": f"Bearer {make_token('rate-other')}"}


def _session(c, headers) -> str:
    ws = c.post("/api/v1/workspaces", json={"name": "R"}, headers=headers).json()["id"]
    store = c.post(
        "/api/v1/stores",
        json={"workspace_id": ws, "name": "S", "currency": "INR", "timezone": "Asia/Kolkata"},
        headers=headers,
    ).json()["id"]
    return c.post(f"/api/v1/stores/{store}/chat/sessions", json={"title": "t"}, headers=headers).json()["id"]


def test_questions_over_the_per_minute_limit_get_429(api, tmp_path):
    app.dependency_overrides[get_settings] = lambda: settings_for_tests(
        storage_local_root=str(tmp_path), jobs_inline=True, analyst_questions_per_minute=3
    )
    mine, theirs = _session(api, HEADERS), _session(api, OTHER)
    codes = [
        api.post(f"/api/v1/chat/sessions/{mine}/messages", json={"question": "What were net sales?"},
                 headers=HEADERS).status_code
        for _ in range(4)
    ]
    assert codes == [200, 200, 200, 429]
    blocked = api.post(f"/api/v1/chat/sessions/{mine}/messages", json={"question": "Net sales?"}, headers=HEADERS)
    assert blocked.json()["code"] == "rate_limited"
    # Limits are per person: someone else is unaffected.
    assert api.post(f"/api/v1/chat/sessions/{theirs}/messages", json={"question": "Net sales?"},
                    headers=OTHER).status_code == 200
