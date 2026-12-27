from __future__ import annotations

from typing import Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel

SLUG_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
CATEGORY_ID_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,31}$"
SKU_CODE_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"
OPTION_ID_PATTERN = r"^[a-z][a-z0-9_-]{0,63}$"
OPTION_VALUE_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


class StrictCamelModel(CamelModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, from_attributes=True, extra="forbid"
    )


class AdminLoginIn(StrictCamelModel):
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


def _clean_string_list(value, field_name: str, *, max_items: int = 50, max_item_length: int = 200):
    if value is None:
        return value
    if not isinstance(value, list):
        raise ValueError(f"{field_name} 必须是字符串列表")
    if len(value) > max_items:
        raise ValueError(f"{field_name} 最多 {max_items} 项")
    cleaned: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ValueError(f"{field_name} 只能包含字符串")
        text = item.strip()
        if not text:
            raise ValueError(f"{field_name} 不能包含空内容")
        if len(text) > max_item_length:
            raise ValueError(f"{field_name} 单项最多 {max_item_length} 个字")
        cleaned.append(text)
    return cleaned


def _check_unique_list(value, field_name: str):
    if value is not None and len(set(value)) != len(value):
        raise ValueError(f"{field_name} 不能重复")
    return value


class CategoryCreateIn(StrictCamelModel):
    id: str | None = Field(default=None, pattern=CATEGORY_ID_PATTERN, max_length=32)
    name: str = Field(min_length=1, max_length=64)
    description: str = Field(default="", max_length=255)
    sort_order: int = Field(default=0)
    is_active: bool = True

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("分类名称不能为空")
        return text


class CategoryUpdateIn(StrictCamelModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=255)
    sort_order: int | None = None
    is_active: bool | None = None

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return value
        text = value.strip()
        if not text:
            raise ValueError("分类名称不能为空")
        return text


class SkuCreateIn(StrictCamelModel):
    spec_label: str = Field(min_length=1, max_length=128)
    code: str = Field(min_length=1, max_length=64, pattern=SKU_CODE_PATTERN)
    price_cents: int = Field(ge=0, le=100_000_000)
    max_per_order: int = Field(default=1, ge=1, le=99)
    fulfillments: list[Literal["pickup", "local_delivery", "express"]] = Field(min_length=1)
    is_active: bool = True
    track_inventory: bool = False
    initial_stock: int = Field(default=0, ge=0, le=1_000_000)
    sort_order: int | None = None

    @field_validator("spec_label")
    @classmethod
    def _strip_spec(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("规格标签不能为空")
        return text

    @field_validator("code")
    @classmethod
    def _strip_code(cls, value: str) -> str:
        return value.strip()

    @field_validator("fulfillments")
    @classmethod
    def _unique_fulfillments(cls, value):
        return _check_unique_list(value, "fulfillments")


class SkuUpdateIn(StrictCamelModel):
    code: str | None = Field(default=None, min_length=1, max_length=64, pattern=SKU_CODE_PATTERN)
    spec_label: str | None = Field(default=None, min_length=1, max_length=128)
    price_cents: int | None = Field(default=None, ge=0, le=100_000_000)
    max_per_order: int | None = Field(default=None, ge=1, le=99)
    is_active: bool | None = None
    track_inventory: bool | None = None
    fulfillments: list[Literal["pickup", "local_delivery", "express"]] | None = Field(
        default=None, min_length=1
    )
    sort_order: int | None = None
    stock_quantity: int | None = Field(default=None, ge=0, le=1_000_000)

    @field_validator("code")
    @classmethod
    def _strip_code(cls, value: str | None) -> str | None:
        return value.strip() if isinstance(value, str) else value

    @field_validator("spec_label")
    @classmethod
    def _strip_spec(cls, value: str | None) -> str | None:
        if value is None:
            return value
        text = value.strip()
        if not text:
            raise ValueError("规格标签不能为空")
        return text

    @field_validator("fulfillments")
    @classmethod
    def _unique_fulfillments(cls, value):
        return _check_unique_list(value, "fulfillments")


class ProductCreateIn(StrictCamelModel):
    name: str = Field(min_length=1, max_length=128)
    slug: str | None = Field(default=None, max_length=128, pattern=SLUG_PATTERN)
    category_id: str = Field(
        min_length=1,
        max_length=32,
        validation_alias=AliasChoices("categoryId", "category"),
        serialization_alias="categoryId",
    )
    tagline: str = Field(default="", max_length=255)
    description: str = Field(min_length=1, max_length=10000)
    story: str = Field(default="", max_length=10000)
    ingredients: list[str] = Field(default_factory=list)
    allergens: list[str] = Field(default_factory=list)
    storage: str = Field(default="", max_length=255)
    shelf_life: str = Field(default="", max_length=255)
    lead_time_days: int = Field(default=0, ge=0, le=30)
    badge: str | None = Field(default=None, max_length=64)
    highlights: list[str] = Field(default_factory=list)
    channels: list[Literal["local", "express"]] = Field(min_length=1)
    sort_order: int = Field(default=0, ge=-100_000, le=100_000)
    demo_note: str | None = Field(default=None, max_length=2000)
    skus: list[SkuCreateIn] = Field(default_factory=list, max_length=20)

    @field_validator("name", "description")
    @classmethod
    def _strip_required(cls, value: str, info) -> str:
        text = value.strip()
        if not text:
            raise ValueError("不能为空")
        return text

    @field_validator("ingredients", "allergens", "highlights")
    @classmethod
    def _clean_lists(cls, value, info):
        return _clean_string_list(value, info.field_name)

    @field_validator("channels")
    @classmethod
    def _unique_channels(cls, value):
        return _check_unique_list(value, "channels")


class ProductUpdateIn(StrictCamelModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    category_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=32,
        validation_alias=AliasChoices("categoryId", "category"),
        serialization_alias="categoryId",
    )
    tagline: str | None = Field(default=None, max_length=255)
    description: str | None = Field(default=None, min_length=1, max_length=10000)
    story: str | None = Field(default=None, max_length=10000)
    ingredients: list[str] | None = None
    allergens: list[str] | None = None
    storage: str | None = Field(default=None, max_length=255)
    shelf_life: str | None = Field(default=None, max_length=255)
    lead_time_days: int | None = Field(default=None, ge=0, le=30)
    badge: str | None = Field(default=None, max_length=64)
    is_active: bool | None = None
    channels: list[Literal["local", "express"]] | None = Field(default=None, min_length=1)
    highlights: list[str] | None = None
    sort_order: int | None = Field(default=None, ge=-100_000, le=100_000)
    demo_note: str | None = Field(default=None, max_length=2000)

    @field_validator("name", "description")
    @classmethod
    def _strip_required(cls, value: str | None) -> str | None:
        if value is None:
            return value
        text = value.strip()
        if not text:
            raise ValueError("不能为空")
        return text

    @field_validator("ingredients", "allergens", "highlights")
    @classmethod
    def _clean_lists(cls, value, info):
        return _clean_string_list(value, info.field_name)

    @field_validator("channels")
    @classmethod
    def _unique_channels(cls, value):
        return _check_unique_list(value, "channels")


class CustomizationChoiceIn(StrictCamelModel):
    value: str = Field(
        min_length=1, max_length=64, pattern=OPTION_VALUE_PATTERN
    )
    label: str = Field(min_length=1, max_length=128)
    price_delta_cents: int = Field(ge=0, le=1_000_000)
    hint: str | None = Field(default=None, max_length=128)


class CustomizationOptionIn(StrictCamelModel):
    id: str = Field(min_length=1, max_length=64, pattern=OPTION_ID_PATTERN)
    type: Literal["text", "choice"]
    label: str = Field(min_length=1, max_length=128)
    group: Literal["cake", "gift", "service", "note"]
    help_text: str | None = Field(default=None, max_length=255)
    required: bool = False
    max_length: int | None = Field(default=None, ge=1, le=255)
    placeholder: str | None = Field(default=None, max_length=255)
    default_value: str = Field(default="", max_length=255)
    choices: list[CustomizationChoiceIn] | None = Field(default=None, max_length=50)


class ProductImageUpdateIn(StrictCamelModel):
    alt_text: str | None = Field(default=None, max_length=255)
    sort_order: int | None = Field(default=None, ge=0, le=100_000)
    is_primary: bool | None = None


class ProductImageOrderIn(StrictCamelModel):
    image_ids: list[int] = Field(max_length=100)


class UpdatedCountOut(CamelModel):
    updated: int


class RefundProcessOut(CamelModel):
    result: str
    order_no: str
