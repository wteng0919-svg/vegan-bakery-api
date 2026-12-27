from __future__ import annotations

from collections.abc import Iterable, Sequence

from sqlalchemy import Select, exists, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.errors import not_found, validation_error
from app.modules.catalog import media
from app.modules.catalog.models import (
    Category,
    CustomizationChoice,
    CustomizationOption,
    Product,
    ProductChannel,
    ProductImage,
    ProductSku,
    SkuFulfillment,
)
from app.modules.catalog.schemas import (
    AdminProductImageOut,
    AdminProductOut,
    AdminProductSkuOut,
    CategoryOut,
    CustomizationChoiceOut,
    CustomizationOptionOut,
    ProductImageOut,
    ProductOut,
    ProductSkuOut,
)
from app.modules.inventory_or_capacity.models import FulfillmentMethod

CHANNELS = ("local", "express")
CATEGORY_FILTERS = ("all", "cake", "dessert", "bakery")  # 兼容旧常量；实际校验以数据库中启用的分类为准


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
        joinedload(Product.images),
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
    if category != "all":
        active_category = session.scalar(
            select(Category.id).where(Category.id == category, Category.is_active.is_(True))
        )
        if active_category is None:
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
    results: list[ProductOut] = []
    for product in products:
        serialized = serialize_product(
            product, allowed_fulfillments=set(allowed_fulfillments), channel=channel
        )
        if serialized.skus:
            results.append(serialized)
    return results


def get_product_by_slug(session: Session, slug: str) -> ProductOut:
    query = _base_product_query().where(Product.slug == slug)
    product = session.scalars(query).unique().one_or_none()
    if product is None:
        raise not_found("没有找到这款烘焙，它可能已经下架或链接有误", field="slug")
    serialized = serialize_product(product, allowed_fulfillments=None, channel=None)
    if not serialized.skus:
        raise not_found("没有找到这款烘焙，它可能已经下架或链接有误", field="slug")
    return serialized


def list_all_products(session: Session) -> list[AdminProductOut]:
    """后台列表：包含下架商品与下架 SKU，并带有图片/分类/库存管理等后台字段。"""
    query = (
        select(Product)
        .options(*_product_load_options())
        .order_by(Product.sort_order, Product.id)
    )
    products = list(session.scalars(query).unique().all())
    return [serialize_admin_product(product) for product in products]


def list_categories(session: Session) -> list[CategoryOut]:
    categories = session.scalars(
        select(Category).where(Category.is_active.is_(True)).order_by(Category.sort_order, Category.id)
    ).all()
    return [
        CategoryOut(value=c.id, label=c.name, description=c.description) for c in categories
    ]


def active_sorted_images(product: Product) -> list[ProductImage]:
    images = [image for image in (product.images or []) if image.is_active]
    return sorted(images, key=lambda image: (image.sort_order, image.id))


def primary_image(product: Product) -> ProductImage | None:
    images = active_sorted_images(product)
    for image in images:
        if image.is_primary:
            return image
    return images[0] if images else None


def product_primary_image_url(product: Product) -> str | None:
    image = primary_image(product)
    return media.media_url_for_path(image.file_path) if image is not None else None


def _serialize_customizations(sku: ProductSku) -> list[CustomizationOptionOut]:
    options: list[CustomizationOptionOut] = []
    for option in sku.customizations:
        if not option.is_active:
            continue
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
    return options


def serialize_sku(
    sku: ProductSku,
    *,
    include_active_flag: bool = False,
    image_url: str | None = None,
):
    options = _serialize_customizations(sku)
    if include_active_flag:
        return AdminProductSkuOut(
            id=sku.id,
            code=sku.code,
            spec_label=sku.spec_label,
            price_cents=sku.price_cents,
            image_key=sku.image_key,
            image_url=image_url,
            fulfillments=[row.fulfillment for row in sku.fulfillment_rows],
            max_per_order=sku.max_per_order,
            customizations=options,
            is_active=sku.is_active,
            track_inventory=sku.track_inventory,
            sort_order=sku.sort_order,
        )
    return ProductSkuOut(
        id=sku.id,
        code=sku.code,
        spec_label=sku.spec_label,
        price_cents=sku.price_cents,
        image_key=sku.image_key,
        image_url=image_url,
        fulfillments=[row.fulfillment for row in sku.fulfillment_rows],
        max_per_order=sku.max_per_order,
        customizations=options,
        is_active=None,
    )


def _image_out(image: ProductImage, *, admin: bool = False):
    url = media.media_url_for_path(image.file_path)
    if admin:
        return AdminProductImageOut(
            id=image.id,
            url=url,
            alt_text=image.alt_text,
            sort_order=image.sort_order,
            is_primary=image.is_primary,
            content_type=image.content_type,
            width=image.width,
            height=image.height,
            size_bytes=image.size_bytes,
        )
    return ProductImageOut(
        id=image.id,
        url=url,
        alt_text=image.alt_text,
        sort_order=image.sort_order,
        is_primary=image.is_primary,
    )


def serialize_product(
    product: Product,
    *,
    allowed_fulfillments: Iterable[str] | None = None,
    channel: str | None = None,
    include_inactive_skus: bool = False,
) -> ProductOut:
    allowed = set(allowed_fulfillments) if allowed_fulfillments is not None else None
    image_url = product_primary_image_url(product)
    images = [_image_out(image) for image in active_sorted_images(product)]
    skus: list[ProductSkuOut] = []
    for sku in product.skus:
        if not sku.is_active and not include_inactive_skus:
            continue
        fulfillments = [row.fulfillment for row in sku.fulfillment_rows]
        if allowed is not None and not any(f in allowed for f in fulfillments):
            continue
        skus.append(
            serialize_sku(
                sku,
                include_active_flag=include_inactive_skus,
                image_url=image_url,
            )
        )
    return ProductOut(
        id=product.id,
        slug=product.slug,
        name=product.name,
        category=product.category_id,
        category_name=product.category.name if product.category is not None else "",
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
        image_url=image_url,
        images=images,
        highlights=list(product.highlights or []),
        demo_note=product.demo_note,
        is_active=product.is_active if include_inactive_skus else None,
        skus=skus,
    )


def serialize_admin_product(product: Product) -> AdminProductOut:
    base = serialize_product(product, include_inactive_skus=True)
    image_url = base.image_url
    admin_images = [_image_out(image, admin=True) for image in active_sorted_images(product)]
    admin_skus = [
        serialize_sku(sku, include_active_flag=True, image_url=image_url) for sku in product.skus
    ]
    return AdminProductOut(
        **base.model_dump(exclude={"images", "skus"}),
        category_is_active=bool(product.category is not None and product.category.is_active),
        sort_order=product.sort_order,
        images=admin_images,
        skus=admin_skus,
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
