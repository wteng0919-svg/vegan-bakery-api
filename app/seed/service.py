"""演示数据初始化服务：幂等、可重复执行，不改写已存在的运营配置。"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.config import get_settings
from app.core.security import hash_password
from app.modules.admin.models import AdminUser
from app.modules.catalog.models import (
    Category,
    CustomizationChoice,
    CustomizationOption,
    Product,
    ProductChannel,
    ProductSku,
    SkuFulfillment,
)
from app.modules.inventory_or_capacity.models import (
    BusinessCalendar,
    DeliveryRegion,
    FulfillmentMethod,
    Inventory,
    PromotionRule,
    Setting,
    ShippingProvince,
    SkuDailyCapacity,
    SlotCapacity,
    SlotTemplate,
    Store,
)
from app.seed import demo_data


def _seed_admin(session: Session) -> bool:
    settings = get_settings()
    username = settings.admin_bootstrap_username
    password = settings.admin_bootstrap_password
    if not username or not password:
        return False
    existing = session.scalar(select(AdminUser).where(AdminUser.username == username))
    if existing:
        return False
    session.add(
        AdminUser(
            username=username,
            password_hash=hash_password(password),
            display_name="演示管理员",
            role="admin",
            is_active=True,
        )
    )
    return True


def _seed_catalog(session: Session) -> dict[str, int]:
    counts = {"categories": 0, "products": 0, "skus": 0, "options": 0, "choices": 0}
    for row in demo_data.CATEGORIES:
        if session.get(Category, row["id"]) is None:
            session.add(
                Category(
                    id=row["id"],
                    name=row["name"],
                    description=row["description"],
                    sort_order=row["sort_order"],
                    is_active=True,
                )
            )
            counts["categories"] += 1

    for p in demo_data.PRODUCTS:
        if session.get(Product, p["id"]) is not None:
            continue
        product = Product(
            id=p["id"],
            slug=p["slug"],
            name=p["name"],
            category_id=p["category_id"],
            tagline=p["tagline"],
            description=p["description"],
            story=p["story"],
            ingredients=p["ingredients"],
            allergens=p["allergens"],
            storage=p["storage"],
            shelf_life=p["shelf_life"],
            lead_time_days=p["lead_time_days"],
            badge=p["badge"],
            image_key=p["image_key"],
            highlights=p["highlights"],
            demo_note=p["demo_note"],
            is_active=True,
            sort_order=p["sort_order"],
        )
        session.add(product)
        session.flush()
        counts["products"] += 1
        for channel in p["channels"]:
            session.add(ProductChannel(product_id=p["id"], channel=channel))
        for s in p["skus"]:
            sku = ProductSku(
                id=s["id"],
                product_id=p["id"],
                code=s["code"],
                spec_label=s["spec_label"],
                price_cents=s["price_cents"],
                image_key=s["image_key"],
                max_per_order=s["max_per_order"],
                track_inventory=s["track_inventory"],
                is_active=True,
                sort_order=s["sort_order"],
            )
            session.add(sku)
            session.flush()
            counts["skus"] += 1
            for fulfillment in s["fulfillments"]:
                session.add(SkuFulfillment(sku_id=s["id"], fulfillment=fulfillment))
            for index, option in enumerate(s["customizations"], start=1):
                opt = CustomizationOption(
                    sku_id=s["id"],
                    option_key=option["key"],
                    type=option["type"],
                    label=option["label"],
                    group_name=option["group"],
                    help_text=option.get("help_text"),
                    required=option.get("required", False),
                    max_length=option.get("max_length"),
                    placeholder=option.get("placeholder"),
                    default_value=option.get("default_value", ""),
                    sort_order=index,
                )
                session.add(opt)
                session.flush()
                counts["options"] += 1
                for c_index, choice in enumerate(option.get("choices", []), start=1):
                    session.add(
                        CustomizationChoice(
                            option_id=opt.id,
                            value=choice["value"],
                            label=choice["label"],
                            price_delta_cents=choice["price_delta_cents"],
                            hint=choice.get("hint"),
                            sort_order=c_index,
                        )
                    )
                    counts["choices"] += 1
    return counts


def _seed_rules(session: Session) -> dict[str, int]:
    counts = {"rules": 0}
    if session.get(Store, demo_data.DEMO_STORE["id"]) is None:
        session.add(Store(**demo_data.DEMO_STORE, is_active=True))
        counts["rules"] += 1

    for row in demo_data.FULFILLMENT_METHODS:
        if session.get(FulfillmentMethod, row["fulfillment"]) is None:
            session.add(FulfillmentMethod(**row, is_active=True))
            counts["rules"] += 1

    for row in demo_data.DELIVERY_REGIONS:
        if session.get(DeliveryRegion, row["id"]) is None:
            session.add(DeliveryRegion(**row, is_active=True))
            counts["rules"] += 1

    existing_promos = set(session.scalars(select(PromotionRule.channel)).all())
    for row in demo_data.PROMOTION_RULES:
        if row["channel"] not in existing_promos:
            session.add(PromotionRule(**row, is_active=True))
            counts["rules"] += 1

    existing_provinces = set(session.scalars(select(ShippingProvince.name)).all())
    for idx, name in enumerate(demo_data.EXPRESS_PROVINCES, start=1):
        if name not in existing_provinces:
            session.add(ShippingProvince(name=name, sort_order=idx, is_active=True))
            counts["rules"] += 1

    existing_templates = {
        (t.fulfillment, t.start_time, t.end_time)
        for t in session.scalars(select(SlotTemplate)).all()
    }
    for row in demo_data.SLOT_TEMPLATES:
        key = (row["fulfillment"], row["start_time"], row["end_time"])
        if key not in existing_templates:
            session.add(SlotTemplate(**row, is_active=True))
            counts["rules"] += 1

    existing_calendar = {
        (c.channel, c.weekday) for c in session.scalars(select(BusinessCalendar)).all()
    }
    for channel in ("local", "express"):
        for weekday in range(7):
            if (channel, weekday) in existing_calendar:
                continue
            override = next(
                (r for r in demo_data.CALENDAR_RULES if r["channel"] == channel and r["weekday"] == weekday),
                None,
            )
            session.add(
                BusinessCalendar(
                    channel=channel,
                    weekday=weekday,
                    is_open=override["is_open"] if override else True,
                    reason=override["reason"] if override else None,
                )
            )
            counts["rules"] += 1

    for key, value in demo_data.SETTINGS.items():
        if session.get(Setting, key) is None:
            session.add(Setting(key=key, value=value))
            counts["rules"] += 1
    return counts


def _seed_capacities(
    session: Session, now: datetime | None, horizon_days: int
) -> dict[str, int]:
    """为未来 horizon_days 天补齐时段容量、SKU 日产能与库存（只补缺失，不覆盖已有）。"""
    start_date = clock.today_local(now)
    end_date = start_date + timedelta(days=horizon_days)
    counts = {"slot_capacities": 0, "sku_daily_capacities": 0, "inventory": 0}

    templates = list(
        session.scalars(
            select(SlotTemplate).where(SlotTemplate.is_active.is_(True)).order_by(SlotTemplate.sort_order)
        ).all()
    )
    existing_slots = {
        (row.slot_date, row.fulfillment, row.start_time, row.end_time)
        for row in session.scalars(
            select(SlotCapacity).where(
                SlotCapacity.slot_date >= start_date, SlotCapacity.slot_date <= end_date
            )
        ).all()
    }
    skus = list(session.scalars(select(ProductSku).where(ProductSku.is_active.is_(True))).all())
    fulfillments_by_sku: dict[str, list[str]] = {}
    for row in session.scalars(select(SkuFulfillment)).all():
        fulfillments_by_sku.setdefault(row.sku_id, []).append(row.fulfillment)

    existing_daily = {
        (row.capacity_date, row.sku_id, row.fulfillment)
        for row in session.scalars(
            select(SkuDailyCapacity).where(
                SkuDailyCapacity.capacity_date >= start_date,
                SkuDailyCapacity.capacity_date <= end_date,
            )
        ).all()
    }

    current = start_date
    while current <= end_date:
        for template in templates:
            key = (current, template.fulfillment, template.start_time, template.end_time)
            if key not in existing_slots:
                session.add(
                    SlotCapacity(
                        slot_date=current,
                        fulfillment=template.fulfillment,
                        start_time=template.start_time,
                        end_time=template.end_time,
                        capacity=template.default_capacity,
                        reserved_quantity=0,
                        confirmed_quantity=0,
                        is_closed=False,
                    )
                )
                counts["slot_capacities"] += 1
        for sku in skus:
            for fulfillment in fulfillments_by_sku.get(sku.id, []):
                key = (current, sku.id, fulfillment)
                if key not in existing_daily:
                    total = (
                        demo_data.DEMO_SKU_DAILY_CAPACITY_EXPRESS
                        if fulfillment == "express"
                        else demo_data.DEMO_SKU_DAILY_CAPACITY_LOCAL
                    )
                    session.add(
                        SkuDailyCapacity(
                            capacity_date=current,
                            sku_id=sku.id,
                            fulfillment=fulfillment,
                            total_quantity=total,
                            reserved_quantity=0,
                            confirmed_quantity=0,
                            is_closed=False,
                        )
                    )
                    counts["sku_daily_capacities"] += 1
        current += timedelta(days=1)

    for sku in skus:
        if not sku.track_inventory:
            continue
        if session.get(Inventory, sku.id) is None:
            session.add(
                Inventory(
                    sku_id=sku.id,
                    stock_quantity=demo_data.DEMO_INITIAL_INVENTORY,
                    reserved_quantity=0,
                    sold_quantity=0,
                )
            )
            counts["inventory"] += 1
    return counts


def seed_demo_data(
    session: Session,
    *,
    now: datetime | None = None,
    horizon_days: int = 30,
    with_admin: bool = True,
) -> dict[str, int]:
    """在单个事务内幂等写入演示数据；调用方负责提交/回滚。"""
    result: dict[str, int] = {}
    result.update(_seed_catalog(session))
    session.flush()
    result.update(_seed_rules(session))
    session.flush()
    result.update(_seed_capacities(session, now, horizon_days))
    if with_admin:
        result["admin"] = 1 if _seed_admin(session) else 0
    session.flush()
    return result
