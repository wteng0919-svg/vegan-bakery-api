"""容量、库存、营业日历、履约规则与站点配置模型。"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core import clock
from app.core.db import Base
from app.modules.catalog.models import ChannelsEnum, FulfillmentEnum


class Store(Base):
    __tablename__ = "stores"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    address: Mapped[str] = mapped_column(String(255), nullable=False)
    hours: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    phone: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    city_label: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    closed_note: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=clock.utcnow_naive)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=clock.utcnow_naive, onupdate=clock.utcnow_naive
    )


class FulfillmentMethod(Base):
    __tablename__ = "fulfillment_methods"

    fulfillment: Mapped[str] = mapped_column(FulfillmentEnum, primary_key=True)
    channel: Mapped[str] = mapped_column(ChannelsEnum, nullable=False)
    label: Mapped[str] = mapped_column(String(64), nullable=False)
    short_label: Mapped[str] = mapped_column(String(32), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    fee_note: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    schedule_title: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    schedule_hint: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    submit_label: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    shipping_fee_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    shipping_label: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    ship_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=clock.utcnow_naive, onupdate=clock.utcnow_naive
    )


class DeliveryRegion(Base):
    __tablename__ = "delivery_regions"
    __table_args__ = (
        CheckConstraint("fee_cents >= 0", name="ck_regions_fee"),
        CheckConstraint("capacity_reduction >= 0", name="ck_regions_reduction"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    short_name: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    fee_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    capacity_reduction: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=clock.utcnow_naive)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=clock.utcnow_naive, onupdate=clock.utcnow_naive
    )


class PromotionRule(Base):
    __tablename__ = "promotion_rules"
    __table_args__ = (
        CheckConstraint("threshold_cents >= 0", name="ck_promotion_threshold"),
        CheckConstraint("discount_cents >= 0", name="ck_promotion_discount"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    channel: Mapped[str] = mapped_column(ChannelsEnum, unique=True, nullable=False)
    label: Mapped[str] = mapped_column(String(128), nullable=False)
    threshold_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    discount_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=clock.utcnow_naive)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=clock.utcnow_naive, onupdate=clock.utcnow_naive
    )


class ShippingProvince(Base):
    __tablename__ = "shipping_provinces"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class SlotTemplate(Base):
    __tablename__ = "slot_templates"
    __table_args__ = (
        UniqueConstraint("fulfillment", "start_time", "end_time", name="uq_slot_template_window"),
        CheckConstraint("default_capacity >= 0", name="ck_slot_template_capacity"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    fulfillment: Mapped[str] = mapped_column(FulfillmentEnum, nullable=False)
    start_time: Mapped[str] = mapped_column(String(5), nullable=False, default="")
    end_time: Mapped[str] = mapped_column(String(5), nullable=False, default="")
    label: Mapped[str] = mapped_column(String(32), nullable=False)
    default_capacity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class BusinessCalendar(Base):
    """按星期配置营业日：channel + weekday(0=周日…6=周六) -> 是否营业。"""

    __tablename__ = "business_calendars"
    __table_args__ = (UniqueConstraint("channel", "weekday", name="uq_calendar_channel_weekday"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    channel: Mapped[str] = mapped_column(ChannelsEnum, nullable=False)
    weekday: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    is_open: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    reason: Mapped[str | None] = mapped_column(String(128), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=clock.utcnow_naive, onupdate=clock.utcnow_naive
    )


class CalendarException(Base):
    __tablename__ = "calendar_exceptions"
    __table_args__ = (UniqueConstraint("channel", "calendar_date", name="uq_calendar_exception_date"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    channel: Mapped[str] = mapped_column(ChannelsEnum, nullable=False)
    calendar_date: Mapped[date] = mapped_column(Date, nullable=False)
    is_open: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reason: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=clock.utcnow_naive)


class SlotCapacity(Base):
    """某营业日、某履约方式、某时段窗口的总容量与占用计数。"""

    __tablename__ = "slot_capacities"
    __table_args__ = (
        UniqueConstraint("slot_date", "fulfillment", "start_time", "end_time", name="uq_slot_capacity_window"),
        CheckConstraint(
            "capacity >= 0 AND reserved_quantity >= 0 AND confirmed_quantity >= 0",
            name="ck_slot_capacity_nonnegative",
        ),
        CheckConstraint(
            "reserved_quantity + confirmed_quantity <= capacity",
            name="ck_slot_capacity_within_total",
        ),
        Index("ix_slot_capacity_date_fulfillment", "slot_date", "fulfillment"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    slot_date: Mapped[date] = mapped_column(Date, nullable=False)
    fulfillment: Mapped[str] = mapped_column(FulfillmentEnum, nullable=False)
    start_time: Mapped[str] = mapped_column(String(5), nullable=False, default="")
    end_time: Mapped[str] = mapped_column(String(5), nullable=False, default="")
    capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    reserved_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    confirmed_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_closed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reason: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=clock.utcnow_naive)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=clock.utcnow_naive, onupdate=clock.utcnow_naive
    )


class SkuDailyCapacity(Base):
    """某营业日、某 SKU、某履约方式的制作/交付/发货能力。"""

    __tablename__ = "sku_daily_capacities"
    __table_args__ = (
        UniqueConstraint("capacity_date", "sku_id", "fulfillment", name="uq_sku_daily_capacity"),
        CheckConstraint(
            "total_quantity >= 0 AND reserved_quantity >= 0 AND confirmed_quantity >= 0",
            name="ck_sku_daily_nonnegative",
        ),
        CheckConstraint(
            "reserved_quantity + confirmed_quantity <= total_quantity",
            name="ck_sku_daily_within_total",
        ),
        Index("ix_sku_daily_date_fulfillment", "capacity_date", "fulfillment"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    capacity_date: Mapped[date] = mapped_column(Date, nullable=False)
    sku_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("product_skus.id", ondelete="RESTRICT"), nullable=False
    )
    fulfillment: Mapped[str] = mapped_column(FulfillmentEnum, nullable=False)
    total_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    reserved_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    confirmed_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_closed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reason: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=clock.utcnow_naive)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=clock.utcnow_naive, onupdate=clock.utcnow_naive
    )


class Inventory(Base):
    """全国寄送等需要可售库存管理的 SKU 库存计数。"""

    __tablename__ = "inventory"
    __table_args__ = (
        CheckConstraint(
            "stock_quantity >= 0 AND reserved_quantity >= 0 AND sold_quantity >= 0",
            name="ck_inventory_nonnegative",
        ),
        CheckConstraint(
            "reserved_quantity + sold_quantity <= stock_quantity",
            name="ck_inventory_within_stock",
        ),
    )

    sku_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("product_skus.id", ondelete="RESTRICT"), primary_key=True
    )
    stock_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reserved_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sold_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=clock.utcnow_naive, onupdate=clock.utcnow_naive
    )


class Setting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=clock.utcnow_naive, onupdate=clock.utcnow_naive
    )
