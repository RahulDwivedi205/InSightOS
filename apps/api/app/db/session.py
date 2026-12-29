from collections.abc import Generator
from uuid import UUID

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session, SessionTransaction, sessionmaker

from app.core.config import get_settings

_settings = get_settings()


def _engine_options(database_url: str, on_vercel: bool, prepared_statements: bool = True) -> dict:
    options: dict = {"pool_pre_ping": True}
    if not database_url.startswith("postgresql"):
        return options
    connect_args: dict = {}
    if on_vercel:
        # Many short-lived function instances: keep few connections each and drop idle ones
        # before the database (or its pooler) does.
        options.update(pool_size=2, max_overflow=3, pool_recycle=240)
        # A frozen instance can wake holding a socket the network silently dropped: bound the
        # connect and let TCP keepalives notice a dead peer in seconds, not the OS's minutes.
        connect_args.update(
            connect_timeout=10,
            keepalives=1,
            keepalives_idle=30,
            keepalives_interval=10,
            keepalives_count=3,
        )
    if not prepared_statements:
        connect_args["prepare_threshold"] = None
    if connect_args:
        options["connect_args"] = connect_args
    return options


engine = create_engine(
    _settings.database_url,
    **_engine_options(
        _settings.database_url, _settings.vercel, _settings.database_prepared_statements
    ),
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

# Keys in Session.info holding the verified tenant context for RLS.
TENANT_USER_KEY = "rls_user_id"
TENANT_WORKSPACE_KEY = "rls_workspace_id"

_SET_CONTEXT_SQL = text(
    "SELECT set_config('app.current_user_id', :uid, true), "
    "set_config('app.current_workspace_id', :wid, true)"
)


def _apply_context(session: Session, connection: Connection) -> None:
    if connection.dialect.name != "postgresql":
        return
    connection.execute(
        _SET_CONTEXT_SQL,
        {
            "uid": session.info.get(TENANT_USER_KEY) or "",
            "wid": session.info.get(TENANT_WORKSPACE_KEY) or "",
        },
    )


@event.listens_for(Session, "after_begin")
def _reapply_tenant_context(
    session: Session, _transaction: SessionTransaction, connection: Connection
) -> None:
    # set_config(..., true) is transaction-local, so every commit would otherwise drop the
    # tenant context and later queries in the same request would see no rows under RLS.
    _apply_context(session, connection)


def _refresh_if_active(db: Session) -> None:
    if db.in_transaction():
        _apply_context(db, db.connection())


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def bind_user_context(db: Session, user_id: str) -> None:
    """Bind the authenticated user: RLS then exposes rows of that user's live workspaces."""
    db.info[TENANT_USER_KEY] = user_id
    _refresh_if_active(db)


def set_tenant_context(db: Session, workspace_id: UUID) -> None:
    """Bind a verified workspace for this session's transactions (API after authorization,
    worker after matching the job row)."""
    db.info[TENANT_WORKSPACE_KEY] = str(workspace_id)
    _refresh_if_active(db)
