from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


class AvailabilitySlotOut(CamelModel):
    id: str
    date: str
    start: str
    end: str
    label: str
    capacity: int
    remaining: int
    status: str
    reason: str | None = None


class SlotCapacityOut(CamelModel):
    id: int
    slot_date: str
    fulfillment: str
    start_time: str
    end_time: str
    capacity: int
    reserved_quantity: int
    confirmed_quantity: int
    is_closed: bool
    reason: str | None = None


class SkuDailyCapacityOut(CamelModel):
    id: int
    capacity_date: str
    sku_id: str
    fulfillment: str
    total_quantity: int
    reserved_quantity: int
    confirmed_quantity: int
    is_closed: bool
    reason: str | None = None


class InventoryOut(CamelModel):
    sku_id: str
    stock_quantity: int
    reserved_quantity: int
    sold_quantity: int


class SlotCapacityUpsertIn(CamelModel):
    date_from: str
    date_to: str
    fulfillment: str
    start_time: str = ""
    end_time: str = ""
    capacity: int = Field(ge=0)
    is_closed: bool = False
    reason: str | None = Field(default=None, max_length=128)


class SkuDailyCapacityUpsertIn(CamelModel):
    date_from: str
    date_to: str
    sku_id: str
    fulfillment: str
    total_quantity: int = Field(ge=0)
    is_closed: bool = False
    reason: str | None = Field(default=None, max_length=128)


class InventoryUpsertIn(CamelModel):
    stock_quantity: int = Field(ge=0)
