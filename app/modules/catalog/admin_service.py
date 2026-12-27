"""后台商品全生命周期管理：分类、商品、SKU、定制项与商品图片。"""

from __future__ import annotations

import secrets

from fastapi import UploadFile
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core import clock
from app.core.errors import AppError, not_found, validation_error
from app.modules.admin.schemas import (
    CategoryCreateIn,
    CategoryUpdateIn,
    CustomizationOptionIn,
    ProductCreateIn,
    ProductImageUpdateIn,
    ProductUpdateIn,
    SkuCreateIn,
    SkuUpdateIn,
)
from app.modules.catalog import media
from app.modules.catalog import service as catalog_service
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
    AdminCategoryOut,
    AdminProductImageOut,
    AdminProductOut,
    CustomizationOptionOut,
)
from app.modules.inventory_or_capacity.models import Inventory

CHANNEL_ALLOWED_FULFILLMENTS: dict[str, set[str]] = {
    "local": {"pickup", "local_delivery"},
    "express": {"express"},
}


# ---------------------------------------------------------------------------
# 通用校验与加载
# ---------------------------------------------------------------------------


def _conflict(message: str, field: str | None = None) -> AppError:
    return AppError("CONFLICT", message, field=field)


def _validate_channels(channels: list[str]) -> None:
    if not channels:
        raise validation_error("至少保留一个销售通道", field="channels")
    if len(set(channels)) != len(channels):
        raise validation_error("销售通道不能重复", field="channels")


def _validate_sku_fulfillments(
    fulfillments: list[str], channels: list[str], *, field: str = "fulfillments"
) -> None:
    if not fulfillments:
        raise validation_error("至少保留一种履约方式", field=field)
    if {f for f in fulfillments} != set(fulfillments):
        raise validation_error("履约方式不能重复", field=field)
    if not channels:
        raise validation_error("商品尚未配置销售通道", field="channels")
    family = set(fulfillments)
    if not any(family <= CHANNEL_ALLOWED_FULFILLMENTS[c] for c in channels):
        raise validation_error(
            "SKU 的履约方式必须与商品销售通道兼容（local 对应 pickup/local_delivery，express 对应 express）",
            field=field,
        )


def _generate_product_id(session: Session) -> str:
    for _ in range(10):
        candidate = f"p-{secrets.token_hex(6)}"
        if session.get(Product, candidate) is None:
            return candidate
    raise _conflict("生成商品 ID 失败，请重试", field="id")


def _generate_slug(session: Session) -> str:
    for _ in range(10):
        candidate = f"product-{secrets.token_hex(4)}"
        if session.scalar(select(Product.id).where(Product.slug == candidate)) is None:
            return candidate
    raise _conflict("生成商品 slug 失败，请重试", field="slug")


def _generate_sku_id(session: Session) -> str:
    for _ in range(10):
        candidate = f"sku-{secrets.token_hex(6)}"
        if session.get(ProductSku, candidate) is None:
            return candidate
    raise _conflict("生成 SKU ID 失败，请重试", field="id")


def _generate_category_id(session: Session) -> str:
    for _ in range(10):
        candidate = f"cat-{secrets.token_hex(4)}"
        if session.get(Category, candidate) is None:
            return candidate
    raise _conflict("生成分类 ID 失败，请重试", field="id")


def _lock_product(session: Session, product_id: str) -> Product:
    locked_id = session.scalar(
        select(Product.id).where(Product.id == product_id).with_for_update()
    )
    if locked_id is None:
        raise not_found("商品不存在", field="productId")
    product = (
        session.scalars(
            select(Product)
            .where(Product.id == product_id)
            .options(*catalog_service._product_load_options())
            .execution_options(populate_existing=True)
        )
        .unique()
        .one()
    )
    return product


def _load_admin_product(session: Session, product_id: str) -> AdminProductOut:
    product = (
        session.scalars(
            select(Product)
            .where(Product.id == product_id)
            .options(*catalog_service._product_load_options())
            .execution_options(populate_existing=True)
        )
        .unique()
        .one_or_none()
    )
    if product is None:
        raise not_found("商品不存在", field="productId")
    return catalog_service.serialize_admin_product(product)


def _require_category(session: Session, category_id: str) -> Category:
    category = session.get(Category, category_id)
    if category is None:
        raise validation_error("商品分类不存在", field="categoryId")
    return category


def _active_skus(product: Product) -> list[ProductSku]:
    return [sku for sku in product.skus if sku.is_active]


def _assert_product_sellable_configuration(
    product: Product, channels: list[str], *, activating: bool = False
) -> None:
    active_skus = _active_skus(product)
    if activating and not active_skus:
        raise validation_error("上架前至少需要一个启用的 SKU", field="isActive")
    for sku in active_skus:
        _validate_sku_fulfillments(
            [row.fulfillment for row in sku.fulfillment_rows],
            channels,
            field="channels",
        )


# ---------------------------------------------------------------------------
# 分类
# ---------------------------------------------------------------------------


def _category_out(category: Category, product_count: int = 0) -> AdminCategoryOut:
    return AdminCategoryOut(
        id=category.id,
        name=category.name,
        description=category.description,
        sort_order=category.sort_order,
        is_active=category.is_active,
        product_count=product_count,
    )


def admin_list_categories(session: Session) -> list[AdminCategoryOut]:
    counts = dict(
        session.execute(
            select(Product.category_id, func.count(Product.id)).group_by(Product.category_id)
        ).all()
    )
    categories = session.scalars(
        select(Category).order_by(Category.sort_order, Category.id)
    ).all()
    return [_category_out(c, int(counts.get(c.id, 0))) for c in categories]


def create_category(session: Session, payload: CategoryCreateIn) -> AdminCategoryOut:
    try:
        with session.begin():
            now = clock.utcnow_naive()
            category_id = payload.id or _generate_category_id(session)
            if session.get(Category, category_id) is not None:
                raise _conflict("分类标识已存在", field="id")
            category = Category(
                id=category_id,
                name=payload.name,
                description=payload.description.strip(),
                sort_order=payload.sort_order,
                is_active=payload.is_active,
                created_at=now,
                updated_at=now,
            )
            session.add(category)
            session.flush()
    except IntegrityError:
        raise _conflict("分类标识已存在", field="id")
    return _category_out(category)


def update_category(
    session: Session, category_id: str, payload: CategoryUpdateIn
) -> AdminCategoryOut:
    with session.begin():
        category = session.scalar(
            select(Category).where(Category.id == category_id).with_for_update()
        )
        if category is None:
            raise not_found("分类不存在", field="categoryId")
        data = payload.model_dump(exclude_unset=True)
        for key in ("name", "description", "sort_order", "is_active"):
            if key in data and data[key] is None:
                raise validation_error("该字段不能为空", field=key)
        if "name" in data:
            category.name = data["name"]
        if "description" in data:
            category.description = data["description"].strip()
        if "sort_order" in data:
            category.sort_order = data["sort_order"]
        if "is_active" in data:
            category.is_active = data["is_active"]
        category.updated_at = clock.utcnow_naive()
        session.flush()
    product_count = int(
        session.scalar(select(func.count(Product.id)).where(Product.category_id == category_id)) or 0
    )
    return _category_out(category, product_count)


# ---------------------------------------------------------------------------
# 商品
# ---------------------------------------------------------------------------


def admin_list_products(session: Session) -> list[AdminProductOut]:
    return catalog_service.list_all_products(session)


def _insert_sku(
    session: Session,
    product: Product,
    payload: SkuCreateIn,
    *,
    sort_order: int,
    now,
) -> ProductSku:
    if not payload.track_inventory and payload.initial_stock > 0:
        raise validation_error(
            "未启用库存管理时不能设置初始库存", field="initialStock"
        )
    if session.scalar(select(ProductSku.id).where(ProductSku.code == payload.code)) is not None:
        raise _conflict("SKU 编码已存在", field="code")
    sku = ProductSku(
        id=_generate_sku_id(session),
        product_id=product.id,
        code=payload.code,
        spec_label=payload.spec_label,
        price_cents=payload.price_cents,
        image_key="",
        max_per_order=payload.max_per_order,
        track_inventory=payload.track_inventory,
        is_active=payload.is_active,
        sort_order=sort_order,
        created_at=now,
        updated_at=now,
    )
    session.add(sku)
    session.flush()
    for fulfillment in sorted(set(payload.fulfillments)):
        session.add(SkuFulfillment(sku_id=sku.id, fulfillment=fulfillment))
    if payload.track_inventory:
        session.add(
            Inventory(
                sku_id=sku.id,
                stock_quantity=payload.initial_stock,
                reserved_quantity=0,
                sold_quantity=0,
                updated_at=now,
            )
        )
    session.flush()
    return sku


def create_product(session: Session, payload: ProductCreateIn) -> AdminProductOut:
    _validate_channels(list(payload.channels))
    try:
        with session.begin():
            now = clock.utcnow_naive()
            if payload.slug is not None:
                if session.scalar(select(Product.id).where(Product.slug == payload.slug)) is not None:
                    raise _conflict("商品 slug 已存在", field="slug")
                slug = payload.slug
            else:
                slug = _generate_slug(session)
            category = _require_category(session, payload.category_id)
            product_id = _generate_product_id(session)
            for sku_payload in payload.skus:
                _validate_sku_fulfillments(list(sku_payload.fulfillments), list(payload.channels))
                if not sku_payload.track_inventory and sku_payload.initial_stock > 0:
                    raise validation_error(
                        "未启用库存管理时不能设置初始库存", field="initialStock"
                    )
                if (
                    session.scalar(
                        select(ProductSku.id).where(ProductSku.code == sku_payload.code)
                    )
                    is not None
                ):
                    raise _conflict("SKU 编码已存在", field="code")
            if len({s.code for s in payload.skus}) != len(payload.skus):
                raise _conflict("SKU 编码已存在", field="code")

            product = Product(
                id=product_id,
                slug=slug,
                name=payload.name,
                category_id=category.id,
                tagline=payload.tagline.strip(),
                description=payload.description,
                story=payload.story,
                ingredients=payload.ingredients,
                allergens=payload.allergens,
                storage=payload.storage.strip(),
                shelf_life=payload.shelf_life.strip(),
                lead_time_days=payload.lead_time_days,
                badge=payload.badge.strip() if isinstance(payload.badge, str) and payload.badge.strip() else None,
                image_key="",
                highlights=payload.highlights,
                demo_note=payload.demo_note,
                is_active=False,  # 新商品默认保存为下架草稿
                sort_order=payload.sort_order,
                created_at=now,
                updated_at=now,
            )
            session.add(product)
            session.flush()
            for channel in payload.channels:
                session.add(ProductChannel(product_id=product.id, channel=channel))
            for index, sku_payload in enumerate(payload.skus, start=1):
                _insert_sku(
                    session,
                    product,
                    sku_payload,
                    sort_order=sku_payload.sort_order if sku_payload.sort_order is not None else index,
                    now=now,
                )
            session.flush()
    except IntegrityError:
        raise _conflict("商品 slug 或 SKU 编码已存在，请刷新后重试", field="slug")
    return _load_admin_product(session, product.id)


def update_product(
    session: Session, product_id: str, payload: ProductUpdateIn
) -> AdminProductOut:
    try:
        with session.begin():
            now = clock.utcnow_naive()
            product = _lock_product(session, product_id)
            data = payload.model_dump(exclude_unset=True)
            activating = data.get("is_active") is True
            category_changed = "category_id" in data
            blocking_null_fields = {
                "name",
                "category_id",
                "tagline",
                "description",
                "story",
                "ingredients",
                "allergens",
                "storage",
                "shelf_life",
                "lead_time_days",
                "is_active",
                "channels",
                "highlights",
                "sort_order",
            }
            for key in blocking_null_fields:
                if key in data and data[key] is None:
                    raise validation_error("该字段不能为空", field=key)

            if category_changed:
                category = _require_category(session, data.pop("category_id"))
                product.category_id = category.id
                category_active = category.is_active
            else:
                category_active = bool(product.category is not None and product.category.is_active)

            channels = data.pop("channels", None)
            if channels is not None:
                _validate_channels(list(channels))
                wanted = set(channels)
                for sku in _active_skus(product):
                    _validate_sku_fulfillments(
                        [row.fulfillment for row in sku.fulfillment_rows],
                        sorted(wanted),
                        field="channels",
                    )
                existing = {row.channel for row in product.channel_rows}
                for row in list(product.channel_rows):
                    if row.channel not in wanted:
                        session.delete(row)
                for channel in sorted(wanted - existing):
                    session.add(ProductChannel(product_id=product.id, channel=channel))
                product_channels = sorted(wanted)
            else:
                product_channels = [row.channel for row in product.channel_rows]

            for key, value in data.items():
                if key in ("ingredients", "allergens", "highlights"):
                    setattr(product, key, value)
                elif key in ("tagline", "storage", "shelf_life", "story"):
                    setattr(product, key, value.strip() if isinstance(value, str) else value)
                elif key == "badge":
                    text = value.strip() if isinstance(value, str) else value
                    product.badge = text or None
                elif key == "demo_note":
                    product.demo_note = value
                else:
                    setattr(product, key, value)

            if product.is_active:
                if not category_active and (activating or category_changed):
                    raise validation_error(
                        "商品所属分类已停用，不能上架该商品", field="categoryId"
                    )
                if activating:
                    _assert_product_sellable_configuration(
                        product, product_channels, activating=True
                    )
                elif channels is not None:
                    for sku in _active_skus(product):
                        _validate_sku_fulfillments(
                            [row.fulfillment for row in sku.fulfillment_rows],
                            product_channels,
                            field="channels",
                        )
            elif channels is not None:
                # 草稿也必须保持已有启用 SKU 与销售通道兼容，避免制造矛盾状态
                for sku in _active_skus(product):
                    _validate_sku_fulfillments(
                        [row.fulfillment for row in sku.fulfillment_rows],
                        product_channels,
                        field="channels",
                    )
            product.updated_at = now
            session.flush()
    except IntegrityError:
        raise _conflict("商品更新与现有数据冲突，请刷新后重试", field="productId")
    return _load_admin_product(session, product_id)


# ---------------------------------------------------------------------------
# SKU
# ---------------------------------------------------------------------------


def create_sku(session: Session, product_id: str, payload: SkuCreateIn) -> AdminProductOut:
    try:
        with session.begin():
            now = clock.utcnow_naive()
            product = _lock_product(session, product_id)
            channels = [row.channel for row in product.channel_rows]
            _validate_sku_fulfillments(list(payload.fulfillments), channels)
            next_sort = payload.sort_order
            if next_sort is None:
                next_sort = (max((sku.sort_order for sku in product.skus), default=0) or 0) + 1
            _insert_sku(session, product, payload, sort_order=next_sort, now=now)
            product.updated_at = now
            session.flush()
    except IntegrityError:
        raise _conflict("SKU 编码已存在", field="code")
    return _load_admin_product(session, product_id)


def update_sku(session: Session, sku_id: str, payload: SkuUpdateIn) -> AdminProductOut:
    try:
        with session.begin():
            now = clock.utcnow_naive()
            sku_row = session.get(ProductSku, sku_id)
            if sku_row is None:
                raise not_found("SKU 不存在", field="skuId")
            product = _lock_product(session, sku_row.product_id)
            sku = next((item for item in product.skus if item.id == sku_id), None)
            if sku is None:
                raise not_found("SKU 不存在", field="skuId")

            data = payload.model_dump(exclude_unset=True)
            for key, value in data.items():
                if key == "stock_quantity":
                    continue
                if value is None:
                    raise validation_error("该字段不能为空", field=key)

            stock_quantity = data.pop("stock_quantity", None)
            fulfillments = data.pop("fulfillments", None)
            channels = [row.channel for row in product.channel_rows]

            if "code" in data:
                code = data["code"]
                existing = session.scalar(
                    select(ProductSku.id).where(
                        ProductSku.code == code, ProductSku.id != sku.id
                    )
                )
                if existing is not None:
                    raise _conflict("SKU 编码已存在", field="code")

            new_track_inventory = data.get("track_inventory", sku.track_inventory)
            if stock_quantity is not None and not new_track_inventory:
                raise validation_error(
                    "该 SKU 未启用库存管理，不能设置库存", field="stockQuantity"
                )

            resulting_fulfillments = (
                list(fulfillments)
                if fulfillments is not None
                else [row.fulfillment for row in sku.fulfillment_rows]
            )
            _validate_sku_fulfillments(resulting_fulfillments, channels)

            for key, value in data.items():
                if key == "spec_label" and isinstance(value, str):
                    value = value.strip()
                setattr(sku, key, value)

            if fulfillments is not None:
                wanted = set(fulfillments)
                existing = {row.fulfillment for row in sku.fulfillment_rows}
                for row in list(sku.fulfillment_rows):
                    if row.fulfillment not in wanted:
                        session.delete(row)
                for fulfillment in sorted(wanted - existing):
                    session.add(SkuFulfillment(sku_id=sku.id, fulfillment=fulfillment))
                session.flush()
                sku = next((item for item in product.skus if item.id == sku_id), sku)
                current_fulfillments = sorted(wanted)
            else:
                current_fulfillments = resulting_fulfillments

            if new_track_inventory:
                inventory = session.scalar(
                    select(Inventory).where(Inventory.sku_id == sku.id).with_for_update()
                )
                if inventory is None:
                    inventory = Inventory(
                        sku_id=sku.id,
                        stock_quantity=stock_quantity if stock_quantity is not None else 0,
                        reserved_quantity=0,
                        sold_quantity=0,
                        updated_at=now,
                    )
                    session.add(inventory)
                elif stock_quantity is not None:
                    if stock_quantity < inventory.reserved_quantity + inventory.sold_quantity:
                        raise validation_error(
                            "库存不能小于已预占与已售出数量之和", field="stockQuantity"
                        )
                    inventory.stock_quantity = stock_quantity
                    inventory.updated_at = now

            if product.is_active and sku.is_active:
                _validate_sku_fulfillments(current_fulfillments, channels)

            sku.updated_at = now
            product.updated_at = now
            session.flush()
    except IntegrityError:
        raise _conflict("SKU 编码已存在", field="code")
    return _load_admin_product(session, product_id_of_sku(session, sku_id))


def product_id_of_sku(session: Session, sku_id: str) -> str:
    product_id = session.scalar(select(ProductSku.product_id).where(ProductSku.id == sku_id))
    if product_id is None:
        raise not_found("SKU 不存在", field="skuId")
    return product_id


# ---------------------------------------------------------------------------
# 定制项
# ---------------------------------------------------------------------------


def _clean_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.strip()
    return text or None


def _validate_customizations_payload(payload: list[CustomizationOptionIn]) -> None:
    if len(payload) > 20:
        raise validation_error("单个 SKU 最多配置 20 个定制项", field="customizations")
    seen_ids: set[str] = set()
    for index, option in enumerate(payload):
        field_prefix = f"customizations[{index}]"
        if option.id in seen_ids:
            raise validation_error("同一 SKU 下定制项 id 不能重复", field=f"{field_prefix}.id")
        seen_ids.add(option.id)
        if not option.label.strip():
            raise validation_error("定制项标题不能为空", field=f"{field_prefix}.label")
        if option.type == "text":
            if option.choices:
                raise validation_error(
                    "文本定制项不能设置选项", field=f"{field_prefix}.choices"
                )
            if option.max_length is not None:
                if len(option.default_value) > option.max_length:
                    raise validation_error(
                        "默认值长度不能超过最大字数限制",
                        field=f"{field_prefix}.defaultValue",
                    )
            elif option.default_value:
                # maxLength 为空时不限制长度，但仍受数据库 255 字符约束（schema 已限制）
                pass
        else:
            if not option.choices:
                raise validation_error(
                    "选项型定制项至少需要一个选项", field=f"{field_prefix}.choices"
                )
            if option.max_length is not None:
                raise validation_error(
                    "选项型定制项不能设置 maxLength", field=f"{field_prefix}.maxLength"
                )
            if option.placeholder is not None:
                raise validation_error(
                    "选项型定制项不能设置 placeholder", field=f"{field_prefix}.placeholder"
                )
            seen_values: set[str] = set()
            for c_index, choice in enumerate(option.choices):
                if choice.value in seen_values:
                    raise validation_error(
                        "同一选项下 value 不能重复",
                        field=f"{field_prefix}.choices[{c_index}].value",
                    )
                seen_values.add(choice.value)
                if not choice.label.strip():
                    raise validation_error(
                        "选项标题不能为空",
                        field=f"{field_prefix}.choices[{c_index}].label",
                    )
            if option.default_value not in seen_values:
                raise validation_error(
                    "选项型定制项的默认值必须是有效选项",
                    field=f"{field_prefix}.defaultValue",
                )


def get_sku_customizations(session: Session, sku_id: str) -> list[CustomizationOptionOut]:
    sku = (
        session.scalars(
            select(ProductSku)
            .where(ProductSku.id == sku_id)
            .options(
                selectinload(ProductSku.customizations).selectinload(CustomizationOption.choices)
            )
            .execution_options(populate_existing=True)
        )
        .unique()
        .one_or_none()
    )
    if sku is None:
        raise not_found("SKU 不存在", field="skuId")
    return catalog_service._serialize_customizations(sku)


def replace_sku_customizations(
    session: Session, sku_id: str, payload: list[CustomizationOptionIn]
) -> list[CustomizationOptionOut]:
    _validate_customizations_payload(payload)
    try:
        with session.begin():
            now = clock.utcnow_naive()
            sku_row = session.get(ProductSku, sku_id)
            if sku_row is None:
                raise not_found("SKU 不存在", field="skuId")
            product = _lock_product(session, sku_row.product_id)
            sku = next((item for item in product.skus if item.id == sku_id), None)
            if sku is None:
                raise not_found("SKU 不存在", field="skuId")

            existing_options = list(sku.customizations)
            by_key = {option.option_key: option for option in existing_options}
            wanted_keys = {option.id for option in payload}

            for index, option_in in enumerate(payload, start=1):
                option = by_key.get(option_in.id)
                if option is None:
                    option = CustomizationOption(
                        sku_id=sku.id,
                        option_key=option_in.id,
                        type=option_in.type,
                        label=option_in.label.strip(),
                        group_name=option_in.group,
                        help_text=_clean_optional_text(option_in.help_text),
                        required=option_in.required,
                        max_length=option_in.max_length,
                        placeholder=_clean_optional_text(option_in.placeholder),
                        default_value=option_in.default_value,
                        sort_order=index,
                        is_active=True,
                    )
                    session.add(option)
                    session.flush()
                    # 新选项的 choices 关系尚未加载，直接使用空映射
                    existing_choices: dict[str, CustomizationChoice] = {}
                else:
                    existing_choices = {choice.value: choice for choice in option.choices}
                    option.type = option_in.type
                    option.label = option_in.label.strip()
                    option.group_name = option_in.group
                    option.help_text = _clean_optional_text(option_in.help_text)
                    option.required = option_in.required
                    option.max_length = option_in.max_length
                    option.placeholder = _clean_optional_text(option_in.placeholder)
                    option.default_value = option_in.default_value
                    option.sort_order = index
                    option.is_active = True

                wanted_values: set[str] = set()
                if option_in.type == "choice":
                    for c_index, choice_in in enumerate(option_in.choices or [], start=1):
                        wanted_values.add(choice_in.value)
                        choice = existing_choices.get(choice_in.value)
                        if choice is None:
                            session.add(
                                CustomizationChoice(
                                    option_id=option.id,
                                    value=choice_in.value,
                                    label=choice_in.label.strip(),
                                    price_delta_cents=choice_in.price_delta_cents,
                                    hint=_clean_optional_text(choice_in.hint),
                                    sort_order=c_index,
                                )
                            )
                        else:
                            choice.label = choice_in.label.strip()
                            choice.price_delta_cents = choice_in.price_delta_cents
                            choice.hint = _clean_optional_text(choice_in.hint)
                            choice.sort_order = c_index
                for value, choice in existing_choices.items():
                    if value not in wanted_values:
                        session.delete(choice)
                session.flush()

            for option in existing_options:
                if option.option_key not in wanted_keys:
                    option.is_active = False
            sku.updated_at = now
            product.updated_at = now
            session.flush()
    except IntegrityError:
        raise _conflict("定制项保存与现有数据冲突，请刷新后重试", field="customizations")
    return get_sku_customizations(session, sku_id)


# ---------------------------------------------------------------------------
# 图片
# ---------------------------------------------------------------------------


def _admin_image_out(image: ProductImage) -> AdminProductImageOut:
    return AdminProductImageOut(
        id=image.id,
        url=media.media_url_for_path(image.file_path),
        alt_text=image.alt_text,
        sort_order=image.sort_order,
        is_primary=image.is_primary,
        content_type=image.content_type,
        width=image.width,
        height=image.height,
        size_bytes=image.size_bytes,
    )


def _sorted_active_images(product: Product) -> list[ProductImage]:
    return sorted(
        [image for image in product.images if image.is_active],
        key=lambda image: (image.sort_order, image.id),
    )


def list_product_images(session: Session, product_id: str) -> list[AdminProductImageOut]:
    if session.scalar(select(Product.id).where(Product.id == product_id)) is None:
        raise not_found("商品不存在", field="productId")
    images = session.scalars(
        select(ProductImage)
        .where(ProductImage.product_id == product_id, ProductImage.is_active.is_(True))
        .order_by(ProductImage.sort_order, ProductImage.id)
    ).all()
    return [_admin_image_out(image) for image in images]


def upload_product_image(
    session: Session,
    product_id: str,
    upload_file: UploadFile,
    *,
    alt_text: str | None = None,
    is_primary: bool | None = None,
) -> AdminProductImageOut:
    raw = media.read_upload_bytes(upload_file)
    processed = media.process_image(raw)
    media.validate_upload_filename(upload_file.filename, processed.extension)
    clean_alt = (alt_text or "").strip()
    if len(clean_alt) > 255:
        raise validation_error("图片说明最多 255 个字", field="altText")
    saved_path = media.save_product_image_file(processed)
    try:
        with session.begin():
            now = clock.utcnow_naive()
            product = _lock_product(session, product_id)
            active_images = _sorted_active_images(product)
            next_sort = (max((img.sort_order for img in active_images), default=0) or 0) + 1
            make_primary = bool(is_primary) or not any(img.is_primary for img in active_images)
            if make_primary:
                for image in active_images:
                    if image.is_primary:
                        image.is_primary = False
                        image.updated_at = now
            image = ProductImage(
                product_id=product.id,
                file_path=saved_path,
                alt_text=clean_alt,
                sort_order=next_sort,
                is_primary=make_primary,
                is_active=True,
                content_type=processed.content_type,
                width=processed.width,
                height=processed.height,
                size_bytes=len(processed.data),
                created_at=now,
                updated_at=now,
            )
            session.add(image)
            product.updated_at = now
            session.flush()
            image_id = image.id
    except IntegrityError:
        media.delete_media_file(saved_path)
        raise _conflict("图片保存冲突，请重试", field="imageId")
    except Exception:
        media.delete_media_file(saved_path)
        raise
    stored = session.get(ProductImage, image_id)
    assert stored is not None
    return _admin_image_out(stored)


def _load_locked_image(
    product: Product, image_id: int
) -> tuple[ProductImage, list[ProductImage]]:
    active_images = _sorted_active_images(product)
    image = next((item for item in active_images if item.id == image_id), None)
    if image is None:
        raise not_found("图片不存在", field="imageId")
    return image, active_images


def update_product_image(
    session: Session, product_id: str, image_id: int, payload: ProductImageUpdateIn
) -> AdminProductImageOut:
    with session.begin():
        now = clock.utcnow_naive()
        product = _lock_product(session, product_id)
        image, active_images = _load_locked_image(product, image_id)
        data = payload.model_dump(exclude_unset=True)
        if "alt_text" in data:
            value = data["alt_text"]
            if value is None:
                value = ""
            if len(value) > 255:
                raise validation_error("图片说明最多 255 个字", field="altText")
            image.alt_text = value.strip()
        if "sort_order" in data:
            if data["sort_order"] is None:
                raise validation_error("排序不能为空", field="sortOrder")
            image.sort_order = int(data["sort_order"])
        if "is_primary" in data:
            if data["is_primary"] is None:
                raise validation_error("主图标记不能为空", field="isPrimary")
            if data["is_primary"]:
                for other in active_images:
                    if other.id != image.id and other.is_primary:
                        other.is_primary = False
                        other.updated_at = now
                image.is_primary = True
            elif image.is_primary:
                others = [item for item in active_images if item.id != image.id]
                if not others:
                    raise validation_error("至少保留一张主图", field="isPrimary")
                image.is_primary = False
                promoted = others[0]
                promoted.is_primary = True
                promoted.updated_at = now
        image.updated_at = now
        product.updated_at = now
        session.flush()
        image_id_value = image.id
    stored = session.get(ProductImage, image_id_value)
    assert stored is not None
    return _admin_image_out(stored)


def reorder_product_images(
    session: Session, product_id: str, image_ids: list[int]
) -> list[AdminProductImageOut]:
    with session.begin():
        now = clock.utcnow_naive()
        product = _lock_product(session, product_id)
        active_images = _sorted_active_images(product)
        active_ids = [image.id for image in active_images]
        if (
            len(image_ids) != len(active_ids)
            or len(set(image_ids)) != len(image_ids)
            or set(image_ids) != set(active_ids)
        ):
            raise validation_error(
                "imageIds 必须且只能包含该商品当前全部展示图片，且不能重复",
                field="imageIds",
            )
        by_id = {image.id: image for image in active_images}
        for order, image_id in enumerate(image_ids, start=1):
            image = by_id[image_id]
            image.sort_order = order
            image.updated_at = now
        product.updated_at = now
        session.flush()
    return list_product_images(session, product_id)


def remove_product_image(
    session: Session, product_id: str, image_id: int
) -> AdminProductOut:
    with session.begin():
        now = clock.utcnow_naive()
        product = _lock_product(session, product_id)
        image, active_images = _load_locked_image(product, image_id)
        was_primary = image.is_primary
        image.is_active = False
        image.is_primary = False
        image.updated_at = now
        remaining = [item for item in active_images if item.id != image.id]
        if remaining and (was_primary or not any(item.is_primary for item in remaining)):
            promoted = remaining[0]
            promoted.is_primary = True
            promoted.updated_at = now
        product.updated_at = now
        session.flush()
    return _load_admin_product(session, product_id)
