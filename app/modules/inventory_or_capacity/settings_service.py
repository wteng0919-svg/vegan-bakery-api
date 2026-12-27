"""后台经营设置服务：修改后的配置与 Quote / 下单 / 公共结算配置立即保持一致。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import clock
from app.core.errors import AppError, not_found, validation_error
from app.modules.inventory_or_capacity.models import (
    DeliveryRegion,
    FulfillmentMethod,
    PromotionRule,
    Setting,
    ShippingProvince,
    Store,
)
from app.modules.inventory_or_capacity.settings_schemas import (
    AdminDeliveryRegionOut,
    AdminExpressSettingsOut,
    AdminPromotionOut,
    AdminStoreOut,
    CancellationSettingsOut,
    CancellationSettingsUpdateIn,
    DeliveryRegionCreateIn,
    DeliveryRegionUpdateIn,
    ExpressSettingsUpdateIn,
    PromotionUpdateIn,
    StoreUpdateIn,
)

PROMOTION_CHANNELS = ("local", "express")
CANCEL_POLICY_KEYS = {"short": "cancel_policy_short", "full": "cancel_policy_full"}
CANCEL_POLICY_MAX_LENGTH = {"short": 200, "full": 2000}


def _conflict(message: str, field: str | None = None) -> AppError:
    return AppError("CONFLICT", message, field=field)


# ----------------------------- 门店 -----------------------------


def _default_store(session: Session, *, lock: bool = False) -> Store:
    query = (
        select(Store)
        .where(Store.is_active.is_(True))
        .order_by(Store.id)
        .limit(1)
    )
    if lock:
        query = query.with_for_update()
    store = session.scalar(query)
    if store is None:
        raise not_found("门店信息尚未配置", field="store")
    return store


def _store_out(store: Store) -> AdminStoreOut:
    return AdminStoreOut(
        id=store.id,
        name=store.name,
        address=store.address,
        hours=store.hours,
        phone=store.phone,
        closed_note=store.closed_note,
        city_label=store.city_label,
    )


def get_store_settings(session: Session) -> AdminStoreOut:
    return _store_out(_default_store(session))


def update_store_settings(session: Session, payload: StoreUpdateIn) -> AdminStoreOut:
    with session.begin():
        store = _default_store(session, lock=True)
        data = payload.model_dump(exclude_unset=True)
        for key in ("name", "address", "hours", "phone", "closed_note", "city_label"):
            if key in data and data[key] is None:
                raise validation_error("该字段不能为空", field=key)
        if "name" in data:
            store.name = data["name"].strip()
        if "address" in data:
            store.address = data["address"].strip()
        if "hours" in data:
            store.hours = data["hours"].strip()
        if "phone" in data:
            store.phone = data["phone"].strip()
        if "closed_note" in data:
            store.closed_note = data["closed_note"].strip()
        if "city_label" in data:
            store.city_label = data["city_label"].strip()
        store.updated_at = clock.utcnow_naive()
        session.flush()
    return _store_out(store)


# ----------------------------- 配送片区 -----------------------------


def _region_out(region: DeliveryRegion) -> AdminDeliveryRegionOut:
    return AdminDeliveryRegionOut(
        id=region.id,
        name=region.name,
        short_name=region.short_name,
        description=region.description,
        fee_cents=region.fee_cents,
        capacity_reduction=region.capacity_reduction,
        sort_order=region.sort_order,
        is_active=region.is_active,
    )


def list_delivery_regions(session: Session) -> list[AdminDeliveryRegionOut]:
    regions = session.scalars(
        select(DeliveryRegion).order_by(DeliveryRegion.sort_order, DeliveryRegion.id)
    ).all()
    return [_region_out(region) for region in regions]


def create_delivery_region(
    session: Session, payload: DeliveryRegionCreateIn
) -> AdminDeliveryRegionOut:
    try:
        with session.begin():
            if session.get(DeliveryRegion, payload.id) is not None:
                raise _conflict("配送片区 id 已存在", field="id")
            now = clock.utcnow_naive()
            region = DeliveryRegion(
                id=payload.id,
                name=payload.name,
                short_name=payload.short_name,
                description=payload.description.strip(),
                fee_cents=payload.fee_cents,
                capacity_reduction=payload.capacity_reduction,
                sort_order=payload.sort_order,
                is_active=payload.is_active,
                created_at=now,
                updated_at=now,
            )
            session.add(region)
            session.flush()
    except IntegrityError:
        raise _conflict("配送片区 id 已存在", field="id")
    return _region_out(region)


def update_delivery_region(
    session: Session, region_id: str, payload: DeliveryRegionUpdateIn
) -> AdminDeliveryRegionOut:
    with session.begin():
        region = session.scalar(
            select(DeliveryRegion).where(DeliveryRegion.id == region_id).with_for_update()
        )
        if region is None:
            raise not_found("配送片区不存在", field="regionId")
        data = payload.model_dump(exclude_unset=True)
        for key in (
            "name",
            "short_name",
            "description",
            "fee_cents",
            "capacity_reduction",
            "sort_order",
            "is_active",
        ):
            if key in data and data[key] is None:
                raise validation_error("该字段不能为空", field=key)
        if "name" in data:
            region.name = data["name"].strip()
        if "short_name" in data:
            region.short_name = data["short_name"].strip()
        if "description" in data:
            region.description = data["description"].strip()
        if "fee_cents" in data:
            region.fee_cents = data["fee_cents"]
        if "capacity_reduction" in data:
            region.capacity_reduction = data["capacity_reduction"]
        if "sort_order" in data:
            region.sort_order = data["sort_order"]
        if "is_active" in data:
            region.is_active = data["is_active"]
        region.updated_at = clock.utcnow_naive()
        session.flush()
    return _region_out(region)


# ----------------------------- 全国快递 -----------------------------


def _express_out(session: Session, method: FulfillmentMethod) -> AdminExpressSettingsOut:
    rows = list(
        session.scalars(
            select(ShippingProvince).order_by(ShippingProvince.sort_order, ShippingProvince.id)
        ).all()
    )
    return AdminExpressSettingsOut(
        shipping_fee_cents=method.shipping_fee_cents,
        shipping_label=method.shipping_label,
        fee_note=method.fee_note,
        ship_note=method.ship_note or "",
        provinces=[row.name for row in rows if row.is_active],
        available_provinces=[row.name for row in rows],
    )


def get_express_settings(session: Session) -> AdminExpressSettingsOut:
    method = session.get(FulfillmentMethod, "express")
    if method is None:
        raise not_found("全国快递配置不存在", field="fulfillment")
    return _express_out(session, method)


def update_express_settings(
    session: Session, payload: ExpressSettingsUpdateIn
) -> AdminExpressSettingsOut:
    with session.begin():
        method = session.scalar(
            select(FulfillmentMethod)
            .where(FulfillmentMethod.fulfillment == "express")
            .with_for_update()
        )
        if method is None:
            raise not_found("全国快递配置不存在", field="fulfillment")
        data = payload.model_dump(exclude_unset=True)
        provinces_input = data.pop("provinces", None)
        for key in ("shipping_fee_cents", "shipping_label", "fee_note"):
            if key in data and data[key] is None:
                raise validation_error("该字段不能为空", field=key)
        if "shipping_fee_cents" in data:
            method.shipping_fee_cents = data["shipping_fee_cents"]
        if "shipping_label" in data:
            method.shipping_label = data["shipping_label"].strip()
        if "fee_note" in data:
            method.fee_note = data["fee_note"].strip()
        if "ship_note" in data:
            value = data["ship_note"]
            if value is None:
                method.ship_note = None
            else:
                cleaned = value.strip()
                method.ship_note = cleaned or None
        if provinces_input is not None:
            cleaned_provinces: list[str] = []
            for item in provinces_input:
                if not isinstance(item, str):
                    raise validation_error("省份必须是字符串", field="provinces")
                name = item.strip()
                if not name:
                    raise validation_error("省份名称不能为空", field="provinces")
                if len(name) > 64:
                    raise validation_error("省份名称最多 64 个字", field="provinces")
                if name in cleaned_provinces:
                    raise validation_error("省份不能重复", field="provinces")
                cleaned_provinces.append(name)
            rows = list(
                session.scalars(
                    select(ShippingProvince)
                    .order_by(ShippingProvince.sort_order, ShippingProvince.id)
                    .with_for_update()
                ).all()
            )
            known = {row.name for row in rows}
            unknown = [name for name in cleaned_provinces if name not in known]
            if unknown:
                raise validation_error(
                    f"包含不支持的省份：{'、'.join(unknown[:3])}", field="provinces"
                )
            wanted = set(cleaned_provinces)
            order_map = {name: index for index, name in enumerate(cleaned_provinces, start=1)}
            for row in rows:
                if row.name in wanted:
                    row.is_active = True
                    row.sort_order = order_map[row.name]
                else:
                    row.is_active = False
        method.updated_at = clock.utcnow_naive()
        session.flush()
    return _express_out(session, method)


# ----------------------------- 自动满减 -----------------------------


def _promotion_out(rule: PromotionRule) -> AdminPromotionOut:
    return AdminPromotionOut(
        channel=rule.channel,
        label=rule.label,
        threshold_cents=rule.threshold_cents,
        discount_cents=rule.discount_cents,
        is_active=rule.is_active,
    )


def list_promotion_rules(session: Session) -> list[AdminPromotionOut]:
    rules = list(session.scalars(select(PromotionRule)).all())
    rules.sort(
        key=lambda rule: (
            PROMOTION_CHANNELS.index(rule.channel) if rule.channel in PROMOTION_CHANNELS else 99,
            rule.id,
        )
    )
    return [_promotion_out(rule) for rule in rules]


def update_promotion_rule(
    session: Session, channel: str, payload: PromotionUpdateIn
) -> AdminPromotionOut:
    if channel not in PROMOTION_CHANNELS:
        raise validation_error("未知的销售通道", field="channel")
    with session.begin():
        rule = session.scalar(
            select(PromotionRule)
            .where(PromotionRule.channel == channel)
            .with_for_update()
        )
        if rule is None:
            raise not_found("该通道的满减规则不存在", field="channel")
        data = payload.model_dump(exclude_unset=True)
        for key in ("label", "threshold_cents", "discount_cents", "is_active"):
            if key in data and data[key] is None:
                raise validation_error("该字段不能为空", field=key)
        if "label" in data:
            rule.label = data["label"].strip()
        if "threshold_cents" in data:
            rule.threshold_cents = data["threshold_cents"]
        if "discount_cents" in data:
            rule.discount_cents = data["discount_cents"]
        if "is_active" in data:
            rule.is_active = data["is_active"]
        if rule.discount_cents > rule.threshold_cents:
            raise validation_error(
                "满减金额不能大于门槛金额，避免产生不合理的负应付逻辑",
                field="discountCents",
            )
        rule.updated_at = clock.utcnow_naive()
        session.flush()
    return _promotion_out(rule)


# ----------------------------- 取消与退款说明 -----------------------------


def _cancellation_out(session: Session) -> CancellationSettingsOut:
    short_row = session.get(Setting, CANCEL_POLICY_KEYS["short"])
    full_row = session.get(Setting, CANCEL_POLICY_KEYS["full"])
    return CancellationSettingsOut(
        short=short_row.value if short_row is not None else "",
        full=full_row.value if full_row is not None else "",
    )


def get_cancellation_settings(session: Session) -> CancellationSettingsOut:
    return _cancellation_out(session)


def update_cancellation_settings(
    session: Session, payload: CancellationSettingsUpdateIn
) -> CancellationSettingsOut:
    with session.begin():
        data = payload.model_dump(exclude_unset=True)
        now = clock.utcnow_naive()
        rows: dict[str, Setting | None] = {}
        for field in ("short", "full"):
            key = CANCEL_POLICY_KEYS[field]
            rows[field] = session.scalar(select(Setting).where(Setting.key == key).with_for_update())
            if field not in data:
                continue
            value = data[field]
            if value is None:
                raise validation_error("取消说明不能为空", field=field)
            text = value.strip()
            if not text:
                raise validation_error("取消说明不能为空", field=field)
            max_len = CANCEL_POLICY_MAX_LENGTH[field]
            if len(text) > max_len:
                raise validation_error(f"取消说明最多 {max_len} 个字", field=field)
            row = rows[field]
            if row is None:
                row = Setting(key=key, value=text, updated_at=now)
                session.add(row)
                session.flush()
                rows[field] = row
            else:
                row.value = text
                row.updated_at = now
        session.flush()
    return _cancellation_out(session)
