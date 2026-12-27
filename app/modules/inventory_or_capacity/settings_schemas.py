"""后台经营设置请求 / 响应结构（门店、配送片区、全国快递、满减、取消说明）。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel

REGION_ID_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,31}$"


class SettingsCamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


class StrictSettingsIn(SettingsCamelModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, from_attributes=True, extra="forbid"
    )


def _strip_required(value: str, field: str) -> str:
    text = value.strip()
    if not text:
        raise ValueError(f"{field}不能为空")
    return text


class AdminStoreOut(SettingsCamelModel):
    id: str
    name: str
    address: str
    hours: str
    phone: str
    closed_note: str
    city_label: str


class StoreUpdateIn(StrictSettingsIn):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    address: str | None = Field(default=None, min_length=1, max_length=255)
    hours: str | None = Field(default=None, max_length=128)
    phone: str | None = Field(default=None, max_length=64)
    closed_note: str | None = Field(default=None, max_length=255)
    city_label: str | None = Field(default=None, max_length=64)

    @field_validator("name", "address")
    @classmethod
    def _required_text(cls, value: str | None) -> str | None:
        if value is None:
            return value
        return _strip_required(value, "名称/地址")


class AdminDeliveryRegionOut(SettingsCamelModel):
    id: str
    name: str
    short_name: str
    description: str
    fee_cents: int
    capacity_reduction: int
    sort_order: int
    is_active: bool


class DeliveryRegionCreateIn(StrictSettingsIn):
    id: str = Field(min_length=1, max_length=32, pattern=REGION_ID_PATTERN)
    name: str = Field(min_length=1, max_length=128)
    short_name: str = Field(min_length=1, max_length=64)
    description: str = Field(default="", max_length=255)
    fee_cents: int = Field(ge=0, le=100_000_000)
    capacity_reduction: int = Field(default=0, ge=0, le=1000)
    sort_order: int = Field(default=0, ge=0, le=100_000)
    is_active: bool = True

    @field_validator("name", "short_name")
    @classmethod
    def _required_text(cls, value: str) -> str:
        return _strip_required(value, "片区名称")


class DeliveryRegionUpdateIn(StrictSettingsIn):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    short_name: str | None = Field(default=None, min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=255)
    fee_cents: int | None = Field(default=None, ge=0, le=100_000_000)
    capacity_reduction: int | None = Field(default=None, ge=0, le=1000)
    sort_order: int | None = Field(default=None, ge=0, le=100_000)
    is_active: bool | None = None

    @field_validator("name", "short_name")
    @classmethod
    def _required_text(cls, value: str | None) -> str | None:
        if value is None:
            return value
        return _strip_required(value, "片区名称")


class AdminExpressSettingsOut(SettingsCamelModel):
    shipping_fee_cents: int
    shipping_label: str
    fee_note: str
    ship_note: str
    provinces: list[str]
    available_provinces: list[str]


class ExpressSettingsUpdateIn(StrictSettingsIn):
    shipping_fee_cents: int | None = Field(default=None, ge=0, le=100_000_000)
    shipping_label: str | None = Field(default=None, min_length=1, max_length=128)
    fee_note: str | None = Field(default=None, max_length=128)
    ship_note: str | None = Field(default=None, max_length=255)
    provinces: list[str] | None = Field(default=None, max_length=40)

    @field_validator("shipping_label")
    @classmethod
    def _strip_label(cls, value: str | None) -> str | None:
        if value is None:
            return value
        return _strip_required(value, "运费说明")


class AdminPromotionOut(SettingsCamelModel):
    channel: str
    label: str
    threshold_cents: int
    discount_cents: int
    is_active: bool


class PromotionUpdateIn(StrictSettingsIn):
    label: str | None = Field(default=None, min_length=1, max_length=128)
    threshold_cents: int | None = Field(default=None, ge=0, le=100_000_000)
    discount_cents: int | None = Field(default=None, ge=0, le=100_000_000)
    is_active: bool | None = None

    @field_validator("label")
    @classmethod
    def _strip_label(cls, value: str | None) -> str | None:
        if value is None:
            return value
        return _strip_required(value, "满减文案")


class CancellationSettingsOut(SettingsCamelModel):
    short: str
    full: str


class CancellationSettingsUpdateIn(StrictSettingsIn):
    short: str | None = Field(default=None, min_length=1, max_length=200)
    full: str | None = Field(default=None, min_length=1, max_length=2000)

    @field_validator("short", "full")
    @classmethod
    def _strip_text(cls, value: str | None) -> str | None:
        if value is None:
            return value
        return _strip_required(value, "取消说明")
