"""公共结算配置：与 Quote / 下单 / 时段使用同一份数据库与环境配置。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.modules.checkout.schemas import (
    CheckoutBookingOut,
    CheckoutCancellationOut,
    CheckoutDeliveryRegionOut,
    CheckoutExpressOut,
    CheckoutOptionsOut,
    CheckoutPromotionOut,
    CheckoutStoreOut,
)
from app.modules.inventory_or_capacity.models import (
    DeliveryRegion,
    FulfillmentMethod,
    PromotionRule,
    Setting,
    ShippingProvince,
    Store,
)
from app.modules.inventory_or_capacity.service import DEFAULT_WINDOW_DAYS

_PROMOTION_CHANNEL_ORDER = {"local": 0, "express": 1}


def _setting_value(session: Session, key: str) -> str:
    row = session.get(Setting, key)
    return row.value if row is not None else ""


def build_checkout_options(session: Session) -> CheckoutOptionsOut:
    settings = get_settings()
    store = session.scalar(
        select(Store).where(Store.is_active.is_(True)).order_by(Store.id).limit(1)
    )
    regions = session.scalars(
        select(DeliveryRegion)
        .where(DeliveryRegion.is_active.is_(True))
        .order_by(DeliveryRegion.sort_order, DeliveryRegion.id)
    ).all()
    express_method = session.get(FulfillmentMethod, "express")
    provinces = list(
        session.scalars(
            select(ShippingProvince.name)
            .where(ShippingProvince.is_active.is_(True))
            .order_by(ShippingProvince.sort_order, ShippingProvince.id)
        ).all()
    )
    promotions = list(
        session.scalars(
            select(PromotionRule).where(PromotionRule.is_active.is_(True))
        ).all()
    )
    promotions.sort(
        key=lambda rule: (_PROMOTION_CHANNEL_ORDER.get(rule.channel, 99), rule.id)
    )
    return CheckoutOptionsOut(
        store=(
            CheckoutStoreOut(
                id=store.id,
                name=store.name,
                address=store.address,
                hours=store.hours,
                phone=store.phone,
                closed_note=store.closed_note,
            )
            if store is not None
            else None
        ),
        delivery_regions=[
            CheckoutDeliveryRegionOut(
                id=region.id,
                name=region.name,
                short_name=region.short_name,
                description=region.description,
                fee_cents=region.fee_cents,
                sort_order=region.sort_order,
            )
            for region in regions
        ],
        express=CheckoutExpressOut(
            shipping_fee_cents=express_method.shipping_fee_cents if express_method else 0,
            shipping_label=express_method.shipping_label if express_method else "",
            ship_note=(express_method.ship_note if express_method and express_method.ship_note else ""),
            provinces=provinces,
        ),
        promotions=[
            CheckoutPromotionOut(
                channel=rule.channel,
                label=rule.label,
                threshold_cents=rule.threshold_cents,
                discount_cents=rule.discount_cents,
            )
            for rule in promotions
        ],
        booking=CheckoutBookingOut(
            window_days=DEFAULT_WINDOW_DAYS,
            reservation_minutes=settings.order_reservation_minutes,
            timezone=settings.timezone,
        ),
        cancellation=CheckoutCancellationOut(
            short=_setting_value(session, "cancel_policy_short"),
            full=_setting_value(session, "cancel_policy_full"),
        ),
    )
