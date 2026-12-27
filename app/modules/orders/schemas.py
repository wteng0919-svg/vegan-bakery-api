from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


class ContactOut(CamelModel):
    name: str
    phone: str


class ResolvedCustomizationOut(CamelModel):
    option_id: str
    label: str
    value: str
    display_value: str
    price_delta_cents: int


class OrderLineOut(CamelModel):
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
    customizations: list[ResolvedCustomizationOut]
    custom_summary: list[str]


class OrderAmountsOut(CamelModel):
    items_subtotal_cents: int
    customization_total_cents: int
    shipping_fee_cents: int
    shipping_label: str
    discount_cents: int
    discount_label: str | None = None
    total_cents: int


class FulfillmentInfoOut(CamelModel):
    channel: str
    fulfillment: str
    label: str
    slot_id: str | None = None
    date: str | None = None
    date_label: str | None = None
    time_label: str | None = None
    region_id: str | None = None
    region_name: str | None = None
    store_name: str | None = None
    store_address: str | None = None
    address_text: str | None = None
    ship_note: str | None = None


class OrderOut(CamelModel):
    order_no: str
    channel: str
    fulfillment: str
    payment_status: str
    production_status: str
    fulfillment_status: str
    items: list[OrderLineOut]
    amounts: OrderAmountsOut
    contact: ContactOut
    fulfillment_info: FulfillmentInfoOut
    cancel_policy: str
    created_at: str
    updated_at: str
    paid_at: str | None = None
    cancelled_at: str | None = None
    client_request_id: str | None = None
    reservation_expires_at: str | None = None
    cancel_reason: str | None = None
    shipped_at: str | None = None
    completed_at: str | None = None
    tracking_company: str | None = None
    tracking_no: str | None = None


class OrderEventOut(CamelModel):
    id: int
    event_type: str
    actor_type: str
    actor_id: str | None = None
    payload: dict[str, Any] | None = None
    created_at: str


class AdminOrderOut(OrderOut):
    customer_id: str
    events: list[OrderEventOut] = Field(default_factory=list)


class OrderTransitionIn(CamelModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")
    field: Literal["productionStatus", "fulfillmentStatus"]
    to: str = Field(min_length=1, max_length=32)
    tracking_company: str | None = Field(default=None, max_length=64)
    tracking_no: str | None = Field(default=None, max_length=64)
    note: str | None = Field(default=None, max_length=255)


class AdminOrderListOut(CamelModel):
    items: list[AdminOrderOut]
    total: int
