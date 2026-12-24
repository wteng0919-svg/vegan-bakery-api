from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    JSON,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core import clock
from app.core.db import Base

ChannelsEnum = SAEnum("local", "express", name="channel_enum")
FulfillmentEnum = SAEnum("pickup", "local_delivery", "express", name="fulfillment_enum")


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=clock.utcnow_naive)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=clock.utcnow_naive, onupdate=clock.utcnow_naive
    )

    products: Mapped[list["Product"]] = relationship(back_populates="category")


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        Index("ix_products_category_active", "category_id", "is_active"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    slug: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    category_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("categories.id", ondelete="RESTRICT"), nullable=False
    )
    tagline: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    description: Mapped[str] = mapped_column(Text, nullable=False)
    story: Mapped[str] = mapped_column(Text, nullable=False, default="")
    ingredients: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    allergens: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    storage: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    shelf_life: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    lead_time_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    badge: Mapped[str | None] = mapped_column(String(64), nullable=True)
    image_key: Mapped[str] = mapped_column(String(32), nullable=False)
    highlights: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    demo_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=clock.utcnow_naive)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=clock.utcnow_naive, onupdate=clock.utcnow_naive
    )

    category: Mapped[Category] = relationship(back_populates="products")
    channel_rows: Mapped[list["ProductChannel"]] = relationship(
        back_populates="product", cascade="all, delete-orphan"
    )
    skus: Mapped[list["ProductSku"]] = relationship(
        back_populates="product", cascade="all, delete-orphan", order_by="ProductSku.sort_order, ProductSku.id"
    )


class ProductChannel(Base):
    __tablename__ = "product_channels"
    __table_args__ = (PrimaryKeyConstraint("product_id", "channel"),)

    product_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("products.id", ondelete="CASCADE"), nullable=False
    )
    channel: Mapped[str] = mapped_column(ChannelsEnum, nullable=False)

    product: Mapped[Product] = relationship(back_populates="channel_rows")


class ProductSku(Base):
    __tablename__ = "product_skus"
    __table_args__ = (
        CheckConstraint("price_cents >= 0", name="ck_skus_price_nonnegative"),
        CheckConstraint("max_per_order >= 1", name="ck_skus_max_per_order"),
        Index("ix_skus_product_active", "product_id", "is_active"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    product_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("products.id", ondelete="RESTRICT"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    spec_label: Mapped[str] = mapped_column(String(128), nullable=False)
    price_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    image_key: Mapped[str] = mapped_column(String(32), nullable=False)
    max_per_order: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    track_inventory: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=clock.utcnow_naive)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=clock.utcnow_naive, onupdate=clock.utcnow_naive
    )

    product: Mapped[Product] = relationship(back_populates="skus")
    fulfillment_rows: Mapped[list["SkuFulfillment"]] = relationship(
        back_populates="sku", cascade="all, delete-orphan"
    )
    customizations: Mapped[list["CustomizationOption"]] = relationship(
        back_populates="sku",
        cascade="all, delete-orphan",
        order_by="CustomizationOption.sort_order, CustomizationOption.id",
    )


class SkuFulfillment(Base):
    __tablename__ = "sku_fulfillments"
    __table_args__ = (PrimaryKeyConstraint("sku_id", "fulfillment"),)

    sku_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("product_skus.id", ondelete="CASCADE"), nullable=False
    )
    fulfillment: Mapped[str] = mapped_column(FulfillmentEnum, nullable=False)

    sku: Mapped[ProductSku] = relationship(back_populates="fulfillment_rows")


class CustomizationOption(Base):
    __tablename__ = "customization_options"
    __table_args__ = (
        UniqueConstraint("sku_id", "option_key", name="uq_customization_option_sku_key"),
        CheckConstraint("max_length IS NULL OR max_length >= 1", name="ck_customization_max_length"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    sku_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("product_skus.id", ondelete="CASCADE"), nullable=False, index=True
    )
    option_key: Mapped[str] = mapped_column(String(64), nullable=False)
    type: Mapped[str] = mapped_column(SAEnum("text", "choice", name="customization_type"), nullable=False)
    label: Mapped[str] = mapped_column(String(128), nullable=False)
    group_name: Mapped[str] = mapped_column(String(32), nullable=False, default="note")
    help_text: Mapped[str | None] = mapped_column(String(255), nullable=True)
    required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    max_length: Mapped[int | None] = mapped_column(Integer, nullable=True)
    placeholder: Mapped[str | None] = mapped_column(String(255), nullable=True)
    default_value: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    sku: Mapped[ProductSku] = relationship(back_populates="customizations")
    choices: Mapped[list["CustomizationChoice"]] = relationship(
        back_populates="option",
        cascade="all, delete-orphan",
        order_by="CustomizationChoice.sort_order, CustomizationChoice.id",
    )


class CustomizationChoice(Base):
    __tablename__ = "customization_choices"
    __table_args__ = (
        UniqueConstraint("option_id", "value", name="uq_customization_choice_value"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    option_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("customization_options.id", ondelete="CASCADE"), nullable=False, index=True
    )
    value: Mapped[str] = mapped_column(String(64), nullable=False)
    label: Mapped[str] = mapped_column(String(128), nullable=False)
    price_delta_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    hint: Mapped[str | None] = mapped_column(String(128), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    option: Mapped[CustomizationOption] = relationship(back_populates="choices")
