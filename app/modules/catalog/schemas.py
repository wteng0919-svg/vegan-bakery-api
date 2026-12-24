from __future__ import annotations

from pydantic import BaseModel, ConfigDict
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


class ProductSkuOut(CamelModel):
    id: str
    code: str
    spec_label: str
    price_cents: int
    image_key: str
    fulfillments: list[str]
    max_per_order: int
    customizations: list[CustomizationOptionOut]
    is_active: bool | None = None


class ProductOut(CamelModel):
    id: str
    slug: str
    name: str
    category: str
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
    highlights: list[str]
    demo_note: str | None = None
    is_active: bool | None = None
    skus: list[ProductSkuOut]


class CategoryOut(CamelModel):
    value: str
    label: str
    description: str
