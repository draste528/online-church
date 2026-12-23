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
    Uuid,
    false,
    func,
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


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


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
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), server_default=func.now())
    is_available: Mapped[bool] = mapped_column(Boolean, default=True)


class ShopOrder(Base):
    """A checked-out cart from the church shop. Declared in docs/church_db_init.sql; also created on startup."""

    __tablename__ = "shop_orders"
    __table_args__ = (CheckConstraint("total >= 0", name="ck_shop_orders_total_non_negative"),)

    order_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    customer_name: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(20), default="accepted")
    total: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), server_default=func.now())

    lines: Mapped[list["ShopOrderLine"]] = relationship(back_populates="order", cascade="all, delete-orphan")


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


class Donation(Base):
    """A donation. Card data is never stored: the table has no column for it."""

    __tablename__ = "donations"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_donations_amount_positive"),
        CheckConstraint(f"target_fund IN {FUND_CODES}", name="ck_donations_target_fund"),
        CheckConstraint(f"payment_status IN {PAYMENT_STATUSES}", name="ck_donations_payment_status"),
    )

    donation_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    # The real table has a foreign key to users; guest donations leave it empty.
    user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default=CURRENCY)
    target_fund: Mapped[str] = mapped_column(String(50), nullable=False)
    payment_status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    minecraft_blocks_awarded: Mapped[int] = mapped_column(nullable=False, default=0)
    transaction_reference: Mapped[str | None] = mapped_column(String(100), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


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
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    last_seen: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=_utcnow)
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    analytics_consent: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    birth_year: Mapped[int | None] = mapped_column(SmallInteger)
    city: Mapped[str | None] = mapped_column(String(80))
    acquisition_source: Mapped[str | None] = mapped_column(String(20))
    preferred_language: Mapped[str | None] = mapped_column(String(2))
    utm_source: Mapped[str | None] = mapped_column(String(100))
    utm_medium: Mapped[str | None] = mapped_column(String(100))
    utm_campaign: Mapped[str | None] = mapped_column(String(100))
    referrer_domain: Mapped[str | None] = mapped_column(String(255))
    device_type: Mapped[str | None] = mapped_column(String(10))


# The application checks for a duplicate first; this index also stops two concurrent "Olga"/"olga" sign-ups.
Index("uq_users_username_lower", func.lower(User.username), unique=True)


class RefreshToken(Base):
    """A login session behind the HttpOnly refresh cookie. Only a SHA-256 of the token is stored;
    logout or a password change deletes the row, which revokes the cookie."""

    __tablename__ = "refresh_tokens"
    __table_args__ = (Index("idx_refresh_tokens_user", "user_id"),)

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AppointmentSlot(Base):
    __tablename__ = "appointment_slots"
    slot_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    priest_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"))
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    closed: Mapped[bool] = mapped_column(Boolean, default=False)


class Appointment(Base):
    __tablename__ = "appointments"
    appointment_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    priest_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"))
    parishioner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"))
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    appointment_type: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(20), default="requested")
    priest: Mapped[User] = relationship(foreign_keys=[priest_id])
    parishioner: Mapped[User] = relationship(foreign_keys=[parishioner_id])


class BookingKey(Base):
    __tablename__ = "appointment_keys"
    parishioner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"), primary_key=True)
    key: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    appointment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("appointments.appointment_id", ondelete="CASCADE"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


active_booking = Appointment.status.in_(("requested", "approved"))
open_slot = AppointmentSlot.closed.is_(False)
Index(
    "uq_active_booking",
    Appointment.priest_id,
    Appointment.scheduled_at,
    unique=True,
    postgresql_where=active_booking,
    sqlite_where=active_booking,
)
Index(
    "uq_open_slot",
    AppointmentSlot.priest_id,
    AppointmentSlot.scheduled_at,
    unique=True,
    postgresql_where=open_slot,
    sqlite_where=open_slot,
)


class OrderEvent(Base):
    __tablename__ = "shop_order_events"
    event_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("shop_orders.order_id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    note: Mapped[str | None] = mapped_column(String(200))
