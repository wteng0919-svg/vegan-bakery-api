from __future__ import annotations

from collections.abc import Iterable, Sequence

from sqlalchemy import Select, and_, exists, select
from sqlalchemy.orm import Session, selectinload

from app.core.errors import not_found, validation_error
from app.modules.catalog.models import (
    Category,
    CustomizationChoice,
    CustomizationOption,
    Product,
    ProductChannel,
    ProductSku,
    SkuFulfillment,
)
from app.modules.catalog.schemas import (
    CategoryOut,
    CustomizationChoiceOut,
    CustomizationOptionOut,
    ProductOut,
    ProductSkuOut,
)
from app.modules.inventory_or_capacity.models import FulfillmentMethod

CHANNELS = ("local", "express")
CATEGORY_FILTERS = ("all", "cake", "dessert", "bakery")


def channel_fulfillments(session: Session, channel: str) -> list[str]:
    """从数据库读取某销售通道当前启用的履约方式。"""
    return list(
        session.scalars(
            select(FulfillmentMethod.fulfillment).where(
                FulfillmentMethod.channel == channel, FulfillmentMethod.is_active.is_(True)
            )
        ).all()
    )


def _product_load_options():
    return (
        selectinload(Product.category),
        selectinload(Product.channel_rows),
        selectinload(Product.skus)
        .selectinload(ProductSku.fulfillment_rows),
        selectinload(Product.skus)
        .selectinload(ProductSku.customizations)
        .selectinload(CustomizationOption.choices),
    )


def _base_product_query() -> Select:
    return (
        select(Product)
        .join(Category, Product.category_id == Category.id)
        .where(Product.is_active.is_(True), Category.is_active.is_(True))
        .options(*_product_load_options())
    )


def list_products(session: Session, channel: str, category: str = "all") -> list[ProductOut]:
    if channel not in CHANNELS:
        raise validation_error("未知的销售通道", field="channel")
    if category not in CATEGORY_FILTERS:
        raise validation_error("未知的商品分类", field="category")
    allowed_fulfillments = channel_fulfillments(session, channel)
    if not allowed_fulfillments:
        return []

    query = _base_product_query().where(
        exists(
            select(ProductChannel.product_id).where(
                ProductChannel.product_id == Product.id, ProductChannel.channel == channel
            )
        ),
        exists(
            select(ProductSku.id)
            .join(SkuFulfillment, SkuFulfillment.sku_id == ProductSku.id)
            .where(
                ProductSku.product_id == Product.id,
                ProductSku.is_active.is_(True),
                SkuFulfillment.fulfillment.in_(allowed_fulfillments),
            )
        ),
    )
    if category != "all":
        query = query.where(Product.category_id == category)
    query = query.order_by(Product.sort_order, Product.id)
    products = list(session.scalars(query).unique().all())
    return [
        serialize_product(product, allowed_fulfillments=set(allowed_fulfillments), channel=channel)
        for product in products
    ]


def get_product_by_slug(session: Session, slug: str) -> ProductOut:
    query = _base_product_query().where(Product.slug == slug)
    product = session.scalars(query).unique().one_or_none()
    if product is None:
        raise not_found("没有找到这款烘焙，它可能已经下架或链接有误", field="slug")
    return serialize_product(product, allowed_fulfillments=None, channel=None)


def list_all_products(session: Session) -> list[ProductOut]:
    """后台列表：包含下架商品与下架 SKU。"""
    query = (
        select(Product)
        .options(*_product_load_options())
        .order_by(Product.sort_order, Product.id)
    )
    products = list(session.scalars(query).unique().all())
    return [serialize_product(product, include_inactive_skus=True) for product in products]


def list_categories(session: Session) -> list[CategoryOut]:
    categories = session.scalars(
        select(Category).where(Category.is_active.is_(True)).order_by(Category.sort_order, Category.id)
    ).all()
    return [
        CategoryOut(value=c.id, label=c.name, description=c.description) for c in categories
    ]


def serialize_sku(sku: ProductSku, *, include_active_flag: bool = False) -> ProductSkuOut:
    options: list[CustomizationOptionOut] = []
    for option in sku.customizations:
        choices = None
        if option.type == "choice":
            choices = [
                CustomizationChoiceOut(
                    value=c.value,
                    label=c.label,
                    price_delta_cents=c.price_delta_cents,
                    hint=c.hint,
                )
                for c in option.choices
            ]
        options.append(
            CustomizationOptionOut(
                id=option.option_key,
                type=option.type,
                label=option.label,
                group=option.group_name,
                help_text=option.help_text,
                required=option.required,
                max_length=option.max_length,
                placeholder=option.placeholder,
                default_value=option.default_value,
                choices=choices,
            )
        )
    return ProductSkuOut(
        id=sku.id,
        code=sku.code,
        spec_label=sku.spec_label,
        price_cents=sku.price_cents,
        image_key=sku.image_key,
        fulfillments=[row.fulfillment for row in sku.fulfillment_rows],
        max_per_order=sku.max_per_order,
        customizations=options,
        is_active=sku.is_active if include_active_flag else None,
    )


def serialize_product(
    product: Product,
    *,
    allowed_fulfillments: Iterable[str] | None = None,
    channel: str | None = None,
    include_inactive_skus: bool = False,
) -> ProductOut:
    allowed = set(allowed_fulfillments) if allowed_fulfillments is not None else None
    skus: list[ProductSkuOut] = []
    for sku in product.skus:
        if not sku.is_active and not include_inactive_skus:
            continue
        fulfillments = [row.fulfillment for row in sku.fulfillment_rows]
        if allowed is not None and not any(f in allowed for f in fulfillments):
            continue
        skus.append(serialize_sku(sku, include_active_flag=include_inactive_skus))
    return ProductOut(
        id=product.id,
        slug=product.slug,
        name=product.name,
        category=product.category_id,
        tagline=product.tagline,
        description=product.description,
        story=product.story,
        ingredients=list(product.ingredients or []),
        allergens=list(product.allergens or []),
        storage=product.storage,
        shelf_life=product.shelf_life,
        lead_time_days=product.lead_time_days,
        badge=product.badge,
        channels=[row.channel for row in product.channel_rows],
        image_key=product.image_key,
        highlights=list(product.highlights or []),
        demo_note=product.demo_note,
        is_active=product.is_active if include_inactive_skus else None,
        skus=skus,
    )


def sku_specs_map(skus: Sequence[ProductSku]) -> dict[str, dict]:
    """辅助：把 ORM SKU（已 selectinload）转为报价领域使用的纯数据。"""
    result: dict[str, dict] = {}
    for sku in skus:
        product = sku.product
        result[sku.id] = {
            "sku": sku,
            "product": product,
            "product_active": bool(product.is_active and product.category.is_active),
            "channels": {row.channel for row in product.channel_rows},
            "fulfillments": {row.fulfillment for row in sku.fulfillment_rows},
        }
    return result
