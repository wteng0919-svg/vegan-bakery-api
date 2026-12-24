from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


class AdminLoginIn(CamelModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class AdminProfileOut(CamelModel):
    id: int
    username: str
    display_name: str
    role: str


class AdminTokenOut(CamelModel):
    token: str
    token_type: str = "Bearer"
    expires_at: str
    admin: AdminProfileOut


class ProductUpdateIn(CamelModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=128)
    tagline: str | None = Field(default=None, max_length=255)
    description: str | None = None
    story: str | None = None
    storage: str | None = Field(default=None, max_length=255)
    shelf_life: str | None = Field(default=None, max_length=255)
    lead_time_days: int | None = Field(default=None, ge=0, le=30)
    badge: str | None = Field(default=None, max_length=64)
    is_active: bool | None = None
    channels: list[Literal["local", "express"]] | None = None


class SkuUpdateIn(CamelModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")
    spec_label: str | None = Field(default=None, min_length=1, max_length=128)
    price_cents: int | None = Field(default=None, ge=0)
    max_per_order: int | None = Field(default=None, ge=1, le=99)
    is_active: bool | None = None
    track_inventory: bool | None = None
    fulfillments: list[Literal["pickup", "local_delivery", "express"]] | None = None


class UpdatedCountOut(CamelModel):
    updated: int


class RefundProcessOut(CamelModel):
    result: str
    order_no: str
