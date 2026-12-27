from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


class CheckoutItemInput(CamelModel):
    # 仅接受 skuId / quantity / customizations；客户端传入的价格、金额等字段一律忽略
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, extra="ignore"
    )

    sku_id: str = Field(min_length=1, max_length=64)
    quantity: int
    customizations: dict[str, str] = Field(default_factory=dict)


class ContactInput(CamelModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore")
    name: str | None = None
    phone: str | None = None


class AddressInput(CamelModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore")
    region_id: str | None = None
    province: str | None = None
    city: str | None = None
    district: str | None = None
    detail: str | None = None


class CheckoutDraft(CamelModel):
    """与前端 CheckoutDraft 对齐；额外字段（金额、状态、运费等）全部忽略。"""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore")

    channel: Literal["local", "express"]
    fulfillment: Literal["pickup", "local_delivery", "express"]
    items: list[CheckoutItemInput] = Field(default_factory=list)
    slot_id: str | None = Field(default=None, max_length=64)
    region_id: str | None = Field(default=None, max_length=32)
    contact: ContactInput | None = None
    address: AddressInput | None = None
    agreement_accepted: bool | None = None
    client_request_id: str | None = Field(default=None, max_length=100)


class QuoteIssueOut(CamelModel):
    code: str
    message: str
    field: str | None = None
    sku_id: str | None = None


class ResolvedCustomizationLineOut(CamelModel):
    option_id: str
    label: str
    value: str
    display_value: str
    price_delta_cents: int


class QuoteLineOut(CamelModel):
    sku_id: str
    product_slug: str
    product_name: str
    sku_label: str
    image_key: str
    image_url: str | None = None
    quantity: int
    base_price_cents: int
    unit_price_cents: int
    line_total_cents: int
    customizations: list[ResolvedCustomizationLineOut]
    custom_summary: list[str]


class PromotionProgressOut(CamelModel):
    label: str
    threshold_cents: int
    discount_cents: int
    remaining_cents: int
    unlocked: bool


class QuoteOut(CamelModel):
    channel: str
    fulfillment: str
    lines: list[QuoteLineOut]
    item_count: int
    items_subtotal_cents: int
    customization_total_cents: int
    shipping_fee_cents: int
    shipping_label: str
    discount_cents: int
    discount_label: str | None = None
    promotion_progress: PromotionProgressOut
    total_cents: int
    eligible: bool
    issues: list[QuoteIssueOut]
    computed_at: str


def dump_ignored_debug_note() -> dict[str, Any]:
    return {}


class CheckoutStoreOut(CamelModel):
    id: str
    name: str
    address: str
    hours: str
    phone: str
    closed_note: str


class CheckoutDeliveryRegionOut(CamelModel):
    id: str
    name: str
    short_name: str
    description: str
    fee_cents: int
    sort_order: int


class CheckoutExpressOut(CamelModel):
    shipping_fee_cents: int
    shipping_label: str
    ship_note: str
    provinces: list[str]


class CheckoutPromotionOut(CamelModel):
    channel: str
    label: str
    threshold_cents: int
    discount_cents: int


class CheckoutBookingOut(CamelModel):
    window_days: int
    reservation_minutes: int
    timezone: str


class CheckoutCancellationOut(CamelModel):
    short: str
    full: str


class CheckoutOptionsOut(CamelModel):
    store: CheckoutStoreOut | None = None
    delivery_regions: list[CheckoutDeliveryRegionOut]
    express: CheckoutExpressOut
    promotions: list[CheckoutPromotionOut]
    booking: CheckoutBookingOut
    cancellation: CheckoutCancellationOut
