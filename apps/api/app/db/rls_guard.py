"""Is the API's own database role exempt from row-level security? Checked once per process.

Tenant isolation rests on RLS. A superuser or BYPASSRLS role silently sees every merchant's
rows, so in production the API refuses to serve with one (see app/main.py). Render checks this
before each deploy (app.predeploy); on Vercel nothing runs before the first request, so the
check lives here too.
"""

from sqlalchemy import text

from app.db.session import engine

_verdict: bool | None = None


def role_bypasses_rls() -> bool:
    global _verdict
    if _verdict is None:
        if engine.dialect.name != "postgresql":
            _verdict = False
        else:
            with engine.connect() as conn:  # an error propagates and is retried next time
                _verdict = bool(conn.execute(text(
                    "SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user"
                )).scalar_one())
    return _verdict
