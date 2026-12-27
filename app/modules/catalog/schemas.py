from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


class CustomizationChoiceOut(CamelModel):
    value: str
    label: str
    price_delta_cents: int
    hint: str | None = None


class CustomizationOptionOut(CamelModel):
    id: str
    type: str
    label: str
    group: str
    help_text: str | None = None
    required: bool = False
    max_length: int | None = None
    placeholder: str | None = None
    default_value: str = ""
    choices: list[CustomizationChoiceOut] | None = None


class ProductImageOut(CamelModel):
    id: int
    url: str
    alt_text: str
    sort_order: int
    is_primary: bool


class AdminProductImageOut(ProductImageOut):
    content_type: str
    width: int
    height: int
    size_bytes: int


class ProductSkuOut(CamelModel):
    id: str
    code: str
    spec_label: str
    price_cents: int
    image_key: str
    image_url: str | None = None
    fulfillments: list[str]
    max_per_order: int
    customizations: list[CustomizationOptionOut]
    is_active: bool | None = None


class AdminProductSkuOut(ProductSkuOut):
    track_inventory: bool
    sort_order: int


class ProductOut(CamelModel):
    id: str
    slug: str
    name: str
    category: str
    category_name: str = ""
    tagline: str
    description: str
    story: str
    ingredients: list[str]
    allergens: list[str]
    storage: str
    shelf_life: str
    lead_time_days: int
    badge: str | None = None
    channels: list[str]
    image_key: str
    image_url: str | None = None
    images: list[ProductImageOut] = Field(default_factory=list)
    highlights: list[str]
    demo_note: str | None = None
    is_active: bool | None = None
    skus: list[ProductSkuOut]


class AdminProductOut(ProductOut):
    category_is_active: bool = True
    sort_order: int = 0
    images: list[AdminProductImageOut] = Field(default_factory=list)
    skus: list[AdminProductSkuOut]


class CategoryOut(CamelModel):
    value: str
    label: str
    description: str


class AdminCategoryOut(CamelModel):
    id: str
    name: str
    description: str
    sort_order: int
    is_active: bool
    product_count: int = 0
