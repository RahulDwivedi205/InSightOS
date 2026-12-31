import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy import false as sa_false
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, utcnow


class Workspace(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "workspaces"

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The shared, read-only guest demo (app.services.demo): synthetic data, never a merchant's.
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=sa_false())


class User(Base, TimestampMixin):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)  # token subject
    display_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # Stored lower-cased; null only for accounts created before InsightOS ran its own sign-in.
    email: Mapped[str | None] = mapped_column(String(320), nullable=True, unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)  # Argon2id
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Guest demo visitors: no email or password, a viewer of the demo workspace only, deleted
    # (with their conversations) by retention once guest_expires_at passes.
    is_guest: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=sa_false())
    guest_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index("ix_users_guest_expires", "guest_expires_at"),)


class AuthSession(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One signed-in device. Holds the SHA-256 of its current refresh token, never the token;
    each refresh revokes the row and starts a new one (rotation)."""

    __tablename__ = "auth_sessions"

    user_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Set when revoked by a refresh (vs logout): tells a benign two-tab race from token theft.
    replaced_by: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(256), nullable=True)

    __table_args__ = (Index("ix_auth_sessions_user", "user_id"),)


class StoredFile(Base, TimestampMixin):
    """A stored file (uploaded CSV, model artifact) when STORAGE_BACKEND=database: Postgres is
    the source of truth and each host's disk only a cache. Tenant-scoped under RLS."""

    __tablename__ = "stored_files"

    key: Mapped[str] = mapped_column(String(512), primary_key=True)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    content: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)

    __table_args__ = (Index("ix_stored_files_workspace", "workspace_id"),)


class AuthToken(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A single-use emailed link (password reset, email verification). Holds the SHA-256 of
    the token, never the token itself."""

    __tablename__ = "auth_tokens"

    user_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    purpose: Mapped[str] = mapped_column(String(32), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index("ix_auth_tokens_user_purpose", "user_id", "purpose"),)


class Membership(Base, TimestampMixin):
    __tablename__ = "memberships"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)

    __table_args__ = (
        CheckConstraint("role IN ('owner', 'editor', 'viewer')", name="ck_memberships_role"),
        # RLS policies look up the current user's workspaces on every tenant-table query.
        Index("ix_memberships_user", "user_id"),
    )


class Invitation(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """An owner's invitation for an email address to join a workspace as editor or viewer.
    Holds the SHA-256 of the emailed token, never the token itself."""

    __tablename__ = "invitations"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    invited_by: Mapped[str | None] = mapped_column(
        String(128), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("role IN ('editor', 'viewer')", name="ck_invitations_role"),
        Index("ix_invitations_workspace", "workspace_id", "created_at"),
        Index("ix_invitations_email", "email"),
    )


class RateLimitCounter(Base):
    """Fixed-window attempt counter, used when Redis is unavailable so limits still hold."""

    __tablename__ = "rate_limit_counters"

    key: Mapped[str] = mapped_column(String(255), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, nullable=False)
    reset_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (Index("ix_rate_limit_counters_reset_at", "reset_at"),)


class Store(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "stores"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    data_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # Optimistic locking for user edits (name, timezone): a PATCH must name the version it read,
    # and the update only applies while the row still has it. Imports bump data_version, not this.
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("workspace_id", "id", name="uq_stores_workspace_id"),
        CheckConstraint("version >= 1", name="ck_stores_version_positive"),
        CheckConstraint("length(currency) = 3", name="ck_stores_currency_len"),
        CheckConstraint("data_version >= 0", name="ck_stores_data_version_nonneg"),
        Index("ix_stores_workspace_id", "workspace_id"),
    )


class Import(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "imports"

    workspace_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    store_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="awaiting_upload")
    mapping: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    counts: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    data_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (
        UniqueConstraint("workspace_id", "store_id", "id", name="uq_imports_tenant_id"),
        ForeignKeyConstraint(
            ["workspace_id", "store_id"],
            ["stores.workspace_id", "stores.id"],
            ondelete="CASCADE",
            name="fk_imports_store",
        ),
        CheckConstraint(
            "status IN ('awaiting_upload', 'validating', 'awaiting_confirmation', "
            "'queued', 'processing', 'succeeded', 'failed', 'canceled')",
            name="ck_imports_status",
        ),
        Index("ix_imports_store_created", "store_id", "created_at"),
    )


class ImportLineage(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "import_lineage"

    workspace_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    store_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    import_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_key: Mapped[str] = mapped_column(String(256), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    previous_value: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    next_value: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "store_id", "import_id"],
            ["imports.workspace_id", "imports.store_id", "imports.id"],
            ondelete="CASCADE",
            name="fk_import_lineage_import",
        ),
        Index("ix_import_lineage_import", "import_id", "sequence"),
        Index("ix_import_lineage_entity", "store_id", "entity_type", "entity_key"),
    )


class Customer(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "customers"

    workspace_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    store_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    external_customer_id: Mapped[str] = mapped_column(String(128), nullable=False)

    __table_args__ = (
        UniqueConstraint("workspace_id", "store_id", "id", name="uq_customers_tenant_id"),
        UniqueConstraint("store_id", "external_customer_id", name="uq_customers_store_ext"),
        ForeignKeyConstraint(
            ["workspace_id", "store_id"],
            ["stores.workspace_id", "stores.id"],
            ondelete="CASCADE",
            name="fk_customers_store",
        ),
    )


class Product(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "products"

    workspace_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    store_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    sku: Mapped[str] = mapped_column(String(128), nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    category: Mapped[str] = mapped_column(String(128), nullable=False, default="Unknown")
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Optional (products.csv unit_cost, stock_on_hand, lead_time_days). Profit, margins and
    # inventory advice are shown only where these are known; nothing is assumed in their place.
    unit_cost_minor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    stock_on_hand: Mapped[int | None] = mapped_column(Integer, nullable=True)
    lead_time_days: Mapped[int | None] = mapped_column(Integer, nullable=True)

    __table_args__ = (
        UniqueConstraint("workspace_id", "store_id", "id", name="uq_products_tenant_id"),
        UniqueConstraint("store_id", "sku", name="uq_products_store_sku"),
        ForeignKeyConstraint(
            ["workspace_id", "store_id"],
            ["stores.workspace_id", "stores.id"],
            ondelete="CASCADE",
            name="fk_products_store",
        ),
        CheckConstraint("unit_cost_minor IS NULL OR unit_cost_minor >= 0", name="ck_products_cost_nonneg"),
        CheckConstraint("stock_on_hand IS NULL OR stock_on_hand >= 0", name="ck_products_stock_nonneg"),
        CheckConstraint("lead_time_days IS NULL OR lead_time_days >= 0", name="ck_products_lead_nonneg"),
    )


class Order(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "orders"

    workspace_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    store_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    external_order_id: Mapped[str] = mapped_column(String(128), nullable=False)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    ordered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    # Optional (orders.csv region): shipping region or state, as the merchant names it.
    region: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (
        UniqueConstraint("workspace_id", "store_id", "id", name="uq_orders_tenant_id"),
        UniqueConstraint("store_id", "external_order_id", name="uq_orders_store_ext"),
        ForeignKeyConstraint(
            ["workspace_id", "store_id"],
            ["stores.workspace_id", "stores.id"],
            ondelete="CASCADE",
            name="fk_orders_store",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "store_id", "customer_id"],
            ["customers.workspace_id", "customers.store_id", "customers.id"],
            ondelete="SET NULL",
            name="fk_orders_customer",
        ),
        CheckConstraint(
            "status IN ('paid', 'fulfilled', 'completed', 'canceled', 'pending')",
            name="ck_orders_status",
        ),
        CheckConstraint("length(currency) = 3", name="ck_orders_currency_len"),
        Index("ix_orders_store_ordered_at", "store_id", "ordered_at"),
        # Matches fk_orders_customer so deleting customers (ON DELETE SET NULL) is an index
        # lookup per row, not a scan of the store's orders.
        Index("ix_orders_tenant_customer", "workspace_id", "store_id", "customer_id"),
    )


class OrderItem(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "order_items"

    workspace_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    store_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    order_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    external_line_id: Mapped[str] = mapped_column(String(128), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    discount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)

    __table_args__ = (
        UniqueConstraint("workspace_id", "store_id", "id", name="uq_order_items_tenant_id"),
        UniqueConstraint("order_id", "external_line_id", name="uq_order_items_order_line"),
        ForeignKeyConstraint(
            ["workspace_id", "store_id", "order_id"],
            ["orders.workspace_id", "orders.store_id", "orders.id"],
            ondelete="CASCADE",
            name="fk_order_items_order",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "store_id", "product_id"],
            ["products.workspace_id", "products.store_id", "products.id"],
            ondelete="RESTRICT",
            name="fk_order_items_product",
        ),
        CheckConstraint("quantity > 0", name="ck_order_items_qty_pos"),
        CheckConstraint("unit_price_minor >= 0", name="ck_order_items_price_nonneg"),
        CheckConstraint("discount_minor >= 0", name="ck_order_items_discount_nonneg"),
        Index("ix_order_items_store_product_order", "store_id", "product_id", "order_id"),
        # Matches fk_order_items_order. Without it the cascade check Postgres runs for every
        # deleted order scanned the store's lines: 50 s to delete a 100k-line import.
        Index("ix_order_items_tenant_order", "workspace_id", "store_id", "order_id"),
    )


class Refund(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "refunds"

    workspace_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    store_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    item_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    external_refund_id: Mapped[str] = mapped_column(String(128), nullable=False)
    refunded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    returned_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (
        UniqueConstraint("store_id", "external_refund_id", name="uq_refunds_store_ext"),
        ForeignKeyConstraint(
            ["workspace_id", "store_id", "item_id"],
            ["order_items.workspace_id", "order_items.store_id", "order_items.id"],
            ondelete="CASCADE",
            name="fk_refunds_item",
        ),
        CheckConstraint("amount_minor >= 0", name="ck_refunds_amount_nonneg"),
        CheckConstraint("returned_quantity >= 0", name="ck_refunds_qty_nonneg"),
        Index("ix_refunds_store_item", "store_id", "item_id"),
    )


class DailyMetric(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "daily_metrics"

    workspace_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    store_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    scope_type: Mapped[str] = mapped_column(String(32), nullable=False)
    scope_key: Mapped[str] = mapped_column(String(128), nullable=False)
    gross_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    discount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    refunded_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    units: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    order_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Cost of goods on lines whose product has a unit cost (units kept, i.e. net of returns),
    # and the net sales of those same lines, so margins are computed on like-for-like lines.
    cost_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    costed_net_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    returned_units: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    coverage_status: Mapped[str] = mapped_column(String(16), nullable=False, default="complete")
    data_version: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "store_id",
            "date",
            "scope_type",
            "scope_key",
            "data_version",
            name="uq_daily_metrics_day_scope_ver",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "store_id"],
            ["stores.workspace_id", "stores.id"],
            ondelete="CASCADE",
            name="fk_daily_metrics_store",
        ),
        CheckConstraint("coverage_status IN ('complete', 'missing')", name="ck_daily_metrics_cov"),
        Index(
            "ix_daily_metrics_lookup",
            "store_id",
            "scope_type",
            "scope_key",
            "date",
            "data_version",
        ),
    )


class CustomerScore(Base, UUIDPrimaryKeyMixin):
    """One customer's RFM figures, segment and churn risk from a model run (the latest run per
    store is kept). Customers are identified only by the merchant's external id."""

    __tablename__ = "customer_scores"

    workspace_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    store_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    run_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    external_customer_id: Mapped[str] = mapped_column(String(128), nullable=False)
    recency_days: Mapped[int] = mapped_column(Integer, nullable=False)
    frequency: Mapped[int] = mapped_column(Integer, nullable=False)
    monetary_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    first_order_date: Mapped[date] = mapped_column(Date, nullable=False)
    last_order_date: Mapped[date] = mapped_column(Date, nullable=False)
    rfm_code: Mapped[str] = mapped_column(String(3), nullable=False)
    segment: Mapped[str] = mapped_column(String(32), nullable=False)
    cluster: Mapped[int | None] = mapped_column(Integer, nullable=True)
    churn_probability: Mapped[float | None] = mapped_column(Float, nullable=True)
    risk_factors: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)

    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "store_id", "run_id"],
            ["model_runs.workspace_id", "model_runs.store_id", "model_runs.id"],
            ondelete="CASCADE",
            name="fk_customer_scores_run",
        ),
        Index("ix_customer_scores_run_segment", "run_id", "segment"),
        Index("ix_customer_scores_run_churn", "run_id", "churn_probability"),
    )


class ModelRun(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "model_runs"

    workspace_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    store_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    task: Mapped[str] = mapped_column(String(32), nullable=False)
    algorithm: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    cutoff_date: Mapped[date] = mapped_column(Date, nullable=False)
    data_version: Mapped[int] = mapped_column(Integer, nullable=False)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    artifact_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")

    __table_args__ = (
        UniqueConstraint("workspace_id", "store_id", "id", name="uq_model_runs_tenant_id"),
        ForeignKeyConstraint(
            ["workspace_id", "store_id"],
            ["stores.workspace_id", "stores.id"],
            ondelete="CASCADE",
            name="fk_model_runs_store",
        ),
    )


class Forecast(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "forecasts"

    workspace_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    store_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    run_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    scope_type: Mapped[str] = mapped_column(String(32), nullable=False)
    scope_key: Mapped[str] = mapped_column(String(128), nullable=False)
    forecast_date: Mapped[date] = mapped_column(Date, nullable=False)
    point_units: Mapped[float] = mapped_column(Float, nullable=False)
    lower_units: Mapped[float | None] = mapped_column(Float, nullable=True)
    upper_units: Mapped[float | None] = mapped_column(Float, nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "run_id",
            "scope_type",
            "scope_key",
            "forecast_date",
            name="uq_forecasts_run_scope_date",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "store_id", "run_id"],
            ["model_runs.workspace_id", "model_runs.store_id", "model_runs.id"],
            ondelete="CASCADE",
            name="fk_forecasts_run",
        ),
        CheckConstraint("point_units >= 0", name="ck_forecasts_point_nonneg"),
        Index("ix_forecasts_store_run_date", "store_id", "run_id", "forecast_date"),
    )


class Anomaly(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "anomalies"

    workspace_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    store_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    run_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    event_date: Mapped[date] = mapped_column(Date, nullable=False)
    scope_type: Mapped[str] = mapped_column(String(32), nullable=False)
    scope_key: Mapped[str] = mapped_column(String(128), nullable=False)
    metric: Mapped[str] = mapped_column(String(64), nullable=False)
    observed: Mapped[float] = mapped_column(Float, nullable=False)
    expected: Mapped[float] = mapped_column(Float, nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="open")
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    # Found by scanning history after the fact (FR-05): labeled, and not raised as a new alert.
    is_backfill: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sa_false()
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "store_id"],
            ["stores.workspace_id", "stores.id"],
            ondelete="CASCADE",
            name="fk_anomalies_store",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "store_id", "run_id"],
            ["model_runs.workspace_id", "model_runs.store_id", "model_runs.id"],
            ondelete="SET NULL",
            name="fk_anomalies_run",
        ),
        CheckConstraint("severity IN ('low', 'medium', 'high')", name="ck_anomalies_severity"),
        CheckConstraint(
            "status IN ('open', 'acknowledged', 'dismissed')",
            name="ck_anomalies_status",
        ),
        Index("ix_anomalies_store_date_status", "store_id", "event_date", "status"),
    )


class Job(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "jobs"

    workspace_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    store_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Server-built job parameters. Never trusted for tenancy: workers re-derive the tenant
    # from this row under RLS.
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint("workspace_id", "idempotency_key", name="uq_jobs_workspace_idem"),
        ForeignKeyConstraint(
            ["workspace_id", "store_id"],
            ["stores.workspace_id", "stores.id"],
            ondelete="CASCADE",
            name="fk_jobs_store",
        ),
        CheckConstraint(
            "status IN ('awaiting_upload', 'validating', 'awaiting_confirmation', "
            "'queued', 'processing', 'succeeded', 'failed', 'canceled')",
            name="ck_jobs_status",
        ),
        CheckConstraint("progress BETWEEN 0 AND 100", name="ck_jobs_progress"),
        CheckConstraint("attempts >= 0 AND max_attempts >= 1", name="ck_jobs_attempts"),
        Index("ix_jobs_store_created", "store_id", "created_at"),
    )


class ChatSession(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "chat_sessions"

    workspace_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    store_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    user_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="New conversation")

    __table_args__ = (
        UniqueConstraint("workspace_id", "store_id", "id", name="uq_chat_sessions_tenant_id"),
        ForeignKeyConstraint(
            ["workspace_id", "store_id"],
            ["stores.workspace_id", "stores.id"],
            ondelete="CASCADE",
            name="fk_chat_sessions_store",
        ),
    )


class ChatMessage(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "chat_messages"

    workspace_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    store_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    session_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    citations: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "store_id", "session_id"],
            ["chat_sessions.workspace_id", "chat_sessions.store_id", "chat_sessions.id"],
            ondelete="CASCADE",
            name="fk_chat_messages_session",
        ),
        CheckConstraint("role IN ('user', 'assistant')", name="ck_chat_messages_role"),
    )


class Feedback(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "feedback"

    workspace_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    store_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    message_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    anomaly_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "store_id"],
            ["stores.workspace_id", "stores.id"],
            ondelete="CASCADE",
            name="fk_feedback_store",
        ),
    )


class AuditEvent(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "audit_events"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )
    actor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    target_type: Mapped[str] = mapped_column(String(64), nullable=False)
    target_id: Mapped[str] = mapped_column(String(128), nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, nullable=False, default=dict)
