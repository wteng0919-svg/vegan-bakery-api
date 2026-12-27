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
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core import clock
from app.core.db import Base
from app.modules.catalog.models import ChannelsEnum, FulfillmentEnum

PaymentStatusEnum = SAEnum("unpaid", "paid", "refunding", "refunded", name="payment_status_enum")
ProductionStatusEnum = SAEnum(
    "pending", "in_progress", "ready", "cancelled", "not_applicable", name="production_status_enum"
)
FulfillmentStatusEnum = SAEnum(
    "unfulfilled",
    "ready_for_pickup",
    "out_for_delivery",
    "shipped",
    "completed",
    "cancelled",
    name="fulfillment_status_enum",
)


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("customer_id", "client_request_id", name="uq_orders_customer_client_request"),
        Index("ix_orders_customer_created", "customer_id", "created_at"),
        Index("ix_orders_expiry_scan", "payment_status", "fulfillment_status", "reservation_expires_at"),
        CheckConstraint("total_cents >= 0", name="ck_orders_total_nonnegative"),
        CheckConstraint(
            "items_subtotal_cents >= 0 AND customization_total_cents >= 0 "
            "AND shipping_fee_cents >= 0 AND discount_cents >= 0",
            name="ck_orders_amounts_nonnegative",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    order_no: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    customer_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    client_request_id: Mapped[str | None] = mapped_column(String(100), nullable=True)

    channel: Mapped[str] = mapped_column(ChannelsEnum, nullable=False)
    fulfillment: Mapped[str] = mapped_column(FulfillmentEnum, nullable=False)

    # 支付、制作、履约是三个独立字段，不能合并成一个不可拆分的大状态。
    payment_status: Mapped[str] = mapped_column(PaymentStatusEnum, nullable=False, default="unpaid")
    production_status: Mapped[str] = mapped_column(ProductionStatusEnum, nullable=False, default="pending")
    fulfillment_status: Mapped[str] = mapped_column(
        FulfillmentStatusEnum, nullable=False, default="unfulfilled"
    )

    items_subtotal_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    customization_total_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    shipping_fee_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    shipping_label: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    discount_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    discount_label: Mapped[str | None] = mapped_column(String(128), nullable=True)
    total_cents: Mapped[int] = mapped_column(Integer, nullable=False)

    slot_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    slot_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    slot_start: Mapped[str | None] = mapped_column(String(5), nullable=True)
    slot_end: Mapped[str | None] = mapped_column(String(5), nullable=True)
    region_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    store_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    cancel_policy: Mapped[str] = mapped_column(Text, nullable=False)
    cancel_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reservation_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    paid_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    shipped_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # 物流字段（真实物流接口本轮不接入，预留由运营填写）
    tracking_company: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tracking_no: Mapped[str | None] = mapped_column(String(64), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=clock.utcnow_naive)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=clock.utcnow_naive, onupdate=clock.utcnow_naive
    )

    address: Mapped["OrderAddress"] = relationship(
        back_populates="order", uselist=False, cascade="all, delete-orphan"
    )
    lines: Mapped[list["OrderLine"]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="OrderLine.line_no",
    )
    events: Mapped[list["OrderEvent"]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="OrderEvent.id",
    )
    reservations: Mapped[list["ResourceReservation"]] = relationship(
        back_populates="order", cascade="all, delete-orphan"
    )


class OrderAddress(Base):
    """下单时的联系人、地址、门店与时段文本快照。"""

    __tablename__ = "order_addresses"

    order_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("orders.id", ondelete="CASCADE"), primary_key=True
    )
    contact_name: Mapped[str] = mapped_column(String(50), nullable=False)
    contact_phone: Mapped[str] = mapped_column(String(20), nullable=False)
    region_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    region_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    province: Mapped[str | None] = mapped_column(String(64), nullable=True)
    city: Mapped[str | None] = mapped_column(String(64), nullable=True)
    district: Mapped[str | None] = mapped_column(String(64), nullable=True)
    detail: Mapped[str | None] = mapped_column(String(255), nullable=True)
    address_text: Mapped[str | None] = mapped_column(String(512), nullable=True)
    fulfillment_label: Mapped[str] = mapped_column(String(64), nullable=False)
    date_label: Mapped[str | None] = mapped_column(String(64), nullable=True)
    time_label: Mapped[str | None] = mapped_column(String(64), nullable=True)
    store_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    store_address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ship_note: Mapped[str | None] = mapped_column(String(255), nullable=True)

    order: Mapped[Order] = relationship(back_populates="address")


class OrderLine(Base):
    __tablename__ = "order_lines"
    __table_args__ = (
        UniqueConstraint("order_id", "line_no", name="uq_order_lines_order_no"),
        CheckConstraint("quantity >= 1", name="ck_order_lines_quantity"),
        CheckConstraint(
            "base_price_cents >= 0 AND unit_price_cents >= 0 AND line_total_cents >= 0",
            name="ck_order_lines_amounts",
        ),
        Index("ix_order_lines_sku", "sku_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    sku_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("product_skus.id", ondelete="RESTRICT"), nullable=False
    )
    product_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("products.id", ondelete="RESTRICT"), nullable=False
    )
    product_slug: Mapped[str] = mapped_column(String(128), nullable=False)
    product_name: Mapped[str] = mapped_column(String(128), nullable=False)
    sku_label: Mapped[str] = mapped_column(String(128), nullable=False)
    image_key: Mapped[str] = mapped_column(String(32), nullable=False)
    # 下单时商品主图的相对 URL 快照；旧订单为空时继续按 image_key 展示
    image_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    base_price_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    line_total_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    custom_summary: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=clock.utcnow_naive)

    order: Mapped[Order] = relationship(back_populates="lines")
    customizations: Mapped[list["OrderLineCustomization"]] = relationship(
        back_populates="line",
        cascade="all, delete-orphan",
        order_by="OrderLineCustomization.sort_order",
    )


class OrderLineCustomization(Base):
    """订单定制文字 / 选项快照，后续商品配置修改不影响历史订单。"""

    __tablename__ = "order_line_customizations"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    order_line_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("order_lines.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    option_key: Mapped[str] = mapped_column(String(64), nullable=False)
    label: Mapped[str] = mapped_column(String(128), nullable=False)
    value: Mapped[str] = mapped_column(String(255), nullable=False)
    display_value: Mapped[str] = mapped_column(String(255), nullable=False)
    price_delta_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    line: Mapped[OrderLine] = relationship(back_populates="customizations")


class OrderEvent(Base):
    __tablename__ = "order_events"
    __table_args__ = (Index("ix_order_events_order_created", "order_id", "created_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("orders.id", ondelete="CASCADE"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_type: Mapped[str] = mapped_column(
        SAEnum("customer", "admin", "system", "payment_provider", name="event_actor_type"),
        nullable=False,
        default="system",
    )
    actor_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=clock.utcnow_naive)

    order: Mapped[Order] = relationship(back_populates="events")


class IdempotencyRecord(Base):
    """下单幂等记录：按 (customer_id, scope, request_key) 唯一，防止重复扣减容量。"""

    __tablename__ = "idempotency_records"
    __table_args__ = (
        UniqueConstraint("customer_id", "scope", "request_key", name="uq_idempotency_customer_scope_key"),
        Index("ix_idempotency_order_no", "order_no"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    customer_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("customers.id", ondelete="CASCADE"), nullable=False
    )
    scope: Mapped[str] = mapped_column(String(32), nullable=False)
    request_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    order_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("orders.id", ondelete="SET NULL"), nullable=True
    )
    order_no: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=clock.utcnow_naive)


class ResourceReservation(Base):
    """订单对时段容量 / SKU 日产能 / 库存的预占记录。

    status: held（未支付预占）-> confirmed（支付后正式占用）/ released（取消或过期释放）。
    """

    __tablename__ = "resource_reservations"
    __table_args__ = (
        UniqueConstraint("order_id", "slot_capacity_id", name="uq_reservation_order_slot"),
        UniqueConstraint("order_id", "sku_daily_capacity_id", name="uq_reservation_order_sku_daily"),
        UniqueConstraint("order_id", "inventory_sku_id", name="uq_reservation_order_inventory"),
        CheckConstraint("quantity >= 1", name="ck_reservation_quantity"),
        Index("ix_reservations_expiry", "status", "expires_at"),
        Index("ix_reservations_slot", "slot_capacity_id", "status", "expires_at"),
        Index("ix_reservations_sku_daily", "sku_daily_capacity_id", "status", "expires_at"),
        Index("ix_reservations_inventory", "inventory_sku_id", "status", "expires_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    slot_capacity_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("slot_capacities.id", ondelete="RESTRICT"), nullable=True
    )
    sku_daily_capacity_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("sku_daily_capacities.id", ondelete="RESTRICT"), nullable=True
    )
    inventory_sku_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("inventory.sku_id", ondelete="RESTRICT"), nullable=True
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        SAEnum("held", "confirmed", "released", name="reservation_status_enum"),
        nullable=False,
        default="held",
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=clock.utcnow_naive)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=clock.utcnow_naive, onupdate=clock.utcnow_naive
    )
    released_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    order: Mapped[Order] = relationship(back_populates="reservations")
