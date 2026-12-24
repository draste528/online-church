"""ORM models. Only the tables the API currently reads or writes are mapped.

The authoritative DDL is docs/church_db_init.sql; the constraints are mirrored here so that the
SQLite database used by local runs and tests behaves like PostgreSQL.
"""

import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    Uuid,
    false,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

ITEM_CATEGORIES = ("candle", "icon", "prosphora", "incense", "cross", "literature")
CURRENCY = "USD"  # the only donation currency; the analytics service filters by the same value
FUND_CODES = ("general", "temple_restoration", "choir", "charity", "minecraft_church")
PAYMENT_STATUSES = ("pending", "completed", "failed")
ROLES = ("parishioner", "priest", "admin")
ACQUISITION_SOURCES = ("friends", "search", "social", "parish", "other")
LANGUAGES = ("ru", "en", "be")
DEVICE_TYPES = ("mobile", "tablet", "desktop")
APPOINTMENT_TYPES = ("confession", "pastoral_talk", "baptism_counseling")
APPOINTMENT_STATUSES = ("requested", "approved", "rejected", "completed")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UtcDateTime(TypeDecorator):
    """TIMESTAMPTZ that always reads back as an aware UTC datetime: SQLite forgets the offset."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect) -> datetime | None:
        return value and value.astimezone(timezone.utc)

    def process_result_value(self, value: datetime | None, dialect) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


class Item(Base):
    """A shop product (candles, icons, prosphora, ...)."""

    __tablename__ = "items"
    __table_args__ = (
        CheckConstraint(f"category IN {ITEM_CATEGORIES}", name="ck_items_category"),
        CheckConstraint("price >= 0", name="ck_items_price_non_negative"),
        CheckConstraint("stock_quantity >= 0", name="ck_items_stock_non_negative"),
        Index("idx_items_category", "category"),
    )

    item_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    title: Mapped[str] = mapped_column(String(150))
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(50))
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    stock_quantity: Mapped[int] = mapped_column(Integer, default=0)
    image_url: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime | None] = mapped_column(UtcDateTime, server_default=func.now())
    is_available: Mapped[bool] = mapped_column(Boolean, default=True)


class ShopOrder(Base):
    """A checked-out cart from the church shop. Declared in docs/church_db_init.sql; also created on startup."""

    __tablename__ = "shop_orders"
    __table_args__ = (
        CheckConstraint("total >= 0", name="ck_shop_orders_total_non_negative"),
        Index("idx_shop_orders_user", "user_id"),
    )

    order_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    # The buyer when logged in; guest orders leave it empty.
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.user_id", ondelete="SET NULL"))
    customer_name: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(20), default="accepted")
    total: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    created_at: Mapped[datetime | None] = mapped_column(UtcDateTime, server_default=func.now())

    lines: Mapped[list["ShopOrderLine"]] = relationship(back_populates="order", cascade="all, delete-orphan")
    events: Mapped[list["ShopOrderEvent"]] = relationship(
        back_populates="order", cascade="all, delete-orphan", order_by="ShopOrderEvent.created_at"
    )


class ShopOrderLine(Base):
    __tablename__ = "shop_order_lines"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_shop_order_lines_quantity_positive"),
        Index("idx_order_lines_order", "order_id"),
    )

    line_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("shop_orders.order_id", ondelete="CASCADE"))
    item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("items.item_id"))
    title: Mapped[str] = mapped_column(String(150))  # snapshot of the title at purchase time
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    line_total: Mapped[Decimal] = mapped_column(Numeric(12, 2))

    order: Mapped[ShopOrder] = relationship(back_populates="lines")


class ShopOrderEvent(Base):
    """One step of an order's status history; the first event (accepted) is written together with the order."""

    __tablename__ = "shop_order_events"
    __table_args__ = (Index("idx_order_events_order", "order_id"),)

    event_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("shop_orders.order_id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(String(200))
    # Set in Python, not by the server: every event of one transaction gets its own, increasing timestamp.
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=_utcnow)

    order: Mapped[ShopOrder] = relationship(back_populates="events")


class Donation(Base):
    """A donation. Card data is never stored: the table has no column for it."""

    __tablename__ = "donations"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_donations_amount_positive"),
        CheckConstraint(f"target_fund IN {FUND_CODES}", name="ck_donations_target_fund"),
        CheckConstraint(f"payment_status IN {PAYMENT_STATUSES}", name="ck_donations_payment_status"),
        Index("idx_donations_user", "user_id"),
    )

    donation_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    # The donor when logged in; guest donations leave it empty.
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.user_id", ondelete="SET NULL"))
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default=CURRENCY)
    target_fund: Mapped[str] = mapped_column(String(50), nullable=False)
    payment_status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    minecraft_blocks_awarded: Mapped[int] = mapped_column(nullable=False, default=0)
    transaction_reference: Mapped[str | None] = mapped_column(String(100), unique=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=_utcnow)


class User(Base):
    """A registered user. Email is stored lower-cased; username keeps its case but is unique ignoring it.

    Demographics (birth_year, city) are kept only with analytics consent: ck_users_demographics_consent.
    UTM tags, referrer and device describe the registration for analytics and are not shown in the profile.
    """

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(f"role IN {ROLES}", name="ck_users_role"),
        CheckConstraint(
            "analytics_consent OR (birth_year IS NULL AND city IS NULL)", name="ck_users_demographics_consent"
        ),
        CheckConstraint("birth_year >= 1900", name="ck_users_birth_year"),
        CheckConstraint(f"acquisition_source IN {ACQUISITION_SOURCES}", name="ck_users_acquisition_source"),
        CheckConstraint(f"preferred_language IN {LANGUAGES}", name="ck_users_preferred_language"),
        CheckConstraint(f"device_type IN {DEVICE_TYPES}", name="ck_users_device_type"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    email: Mapped[str] = mapped_column(String(255), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    first_name: Mapped[str | None] = mapped_column(String(100))
    last_name: Mapped[str | None] = mapped_column(String(100))
    phone_number: Mapped[str | None] = mapped_column(String(20), unique=True)
    role: Mapped[str] = mapped_column(String(20), default="parishioner")
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=_utcnow)
    last_seen: Mapped[datetime | None] = mapped_column(UtcDateTime, default=_utcnow)
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    # Brute-force protection: failures in a row, and the account is locked until locked_until.
    failed_login_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(UtcDateTime)
    last_login_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    email_verified_at: Mapped[datetime | None] = mapped_column(UtcDateTime)  # NULL until the emailed link is opened
    analytics_consent: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    birth_year: Mapped[int | None] = mapped_column(SmallInteger)
    city: Mapped[str | None] = mapped_column(String(80))
    acquisition_source: Mapped[str | None] = mapped_column(String(20))
    preferred_language: Mapped[str | None] = mapped_column(String(5), default="ru", server_default="ru")
    utm_source: Mapped[str | None] = mapped_column(String(100))
    utm_medium: Mapped[str | None] = mapped_column(String(100))
    utm_campaign: Mapped[str | None] = mapped_column(String(100))
    referrer_domain: Mapped[str | None] = mapped_column(String(255))
    device_type: Mapped[str | None] = mapped_column(String(10))

    @property
    def email_verified(self) -> bool:
        return self.email_verified_at is not None


# The application checks for a duplicate first; this index also stops two concurrent "Olga"/"olga" sign-ups.
Index("uq_users_username_lower", func.lower(User.username), unique=True)


class RefreshToken(Base):
    """One refresh token behind the HttpOnly cookie. Only a SHA-256 of the token is stored.

    Every /refresh revokes the presented token and issues a new one in the same family. A revoked token
    that comes back means it was copied: the whole family (every device of that login) is revoked.
    Revoked rows are kept until they expire, so that such a reuse can still be recognised.
    """

    __tablename__ = "refresh_tokens"
    __table_args__ = (
        Index("idx_refresh_tokens_user", "user_id"),
        Index("uq_refresh_tokens_hash", "token_hash", unique=True),
    )

    token_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"))
    token_hash: Mapped[str] = mapped_column(String(64))
    family_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=_utcnow)
    user_agent: Mapped[str | None] = mapped_column(String(200))


class AppointmentSlot(Base):
    """Half an hour a priest has opened for booking. It is taken while an appointment that is not rejected exists
    for the same priest and time; a rejected request frees it again."""

    __tablename__ = "appointment_slots"
    __table_args__ = (UniqueConstraint("priest_id", "scheduled_at", name="uq_appointment_slots_priest_time"),)

    slot_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    priest_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"))
    scheduled_at: Mapped[datetime] = mapped_column(UtcDateTime)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=_utcnow)


class Appointment(Base):
    """A parishioner's request to meet a priest."""

    __tablename__ = "appointments"
    __table_args__ = (
        CheckConstraint(f"appointment_type IN {APPOINTMENT_TYPES}", name="ck_appointments_type"),
        CheckConstraint(f"status IN {APPOINTMENT_STATUSES}", name="ck_appointments_status"),
        Index("idx_appointments_priest_date", "priest_id", "scheduled_at"),
        # The last line of defence against double booking; the API also locks the slot row.
        Index(
            "uq_appointments_active_slot",
            "priest_id",
            "scheduled_at",
            unique=True,
            postgresql_where=text("status <> 'rejected'"),
            sqlite_where=text("status <> 'rejected'"),
        ),
        Index("uq_appointments_idempotency", "parishioner_id", "idempotency_key", unique=True),
    )

    appointment_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    parishioner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"))
    priest_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"))
    scheduled_at: Mapped[datetime] = mapped_column(UtcDateTime)
    appointment_type: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(20), default="requested", server_default="requested")
    notes: Mapped[str | None] = mapped_column(Text)
    # The Idempotency-Key of the request that created the row: a repeated POST finds it instead of booking again.
    idempotency_key: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=_utcnow)

    parishioner: Mapped[User] = relationship(foreign_keys=parishioner_id)
    priest: Mapped[User] = relationship(foreign_keys=priest_id)
