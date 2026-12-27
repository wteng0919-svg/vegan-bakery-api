"""结算报价服务：始终由服务端根据数据库中的 SKU、规则与真实容量重新计算。"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core import clock
from app.core.errors import validation_error
from app.modules.catalog.models import CustomizationChoice, CustomizationOption, Product, ProductSku
from app.modules.catalog.service import product_primary_image_url
from app.modules.checkout.domain import (
    MAX_CART_LINES,
    CartItemData,
    ChoiceSpec,
    OptionSpec,
    PromotionProgress,
    PromotionSpec,
    QuoteIssue,
    QuoteLine,
    SkuSpec,
    compute_promotion,
    compute_totals,
    evaluate_items,
    pick_primary_issue,
)
from app.modules.checkout.schemas import (
    CheckoutDraft,
    PromotionProgressOut,
    QuoteIssueOut,
    QuoteLineOut,
    QuoteOut,
    ResolvedCustomizationLineOut,
)
from app.modules.inventory_or_capacity.models import (
    DeliveryRegion,
    FulfillmentMethod,
    PromotionRule,
)
from app.modules.inventory_or_capacity.service import SlotInfo, get_slots


@dataclass
class QuoteContext:
    quote: QuoteOut
    issues: list[QuoteIssue]
    lines: tuple[QuoteLine, ...]
    channel: str
    fulfillment: str
    fulfillment_allowed: bool
    method: FulfillmentMethod | None
    region: DeliveryRegion | None
    slot: SlotInfo | None
    specs: dict[str, SkuSpec]
    items_subtotal_cents: int
    customization_total_cents: int
    shipping_fee_cents: int
    shipping_label: str
    discount_cents: int
    discount_label: str | None
    total_cents: int


def load_active_methods(session: Session) -> dict[str, FulfillmentMethod]:
    rows = session.scalars(
        select(FulfillmentMethod).where(FulfillmentMethod.is_active.is_(True))
    ).all()
    return {row.fulfillment: row for row in rows}


def channel_fulfillments_map(methods: dict[str, FulfillmentMethod]) -> dict[str, set[str]]:
    mapping: dict[str, set[str]] = {}
    for method in methods.values():
        mapping.setdefault(method.channel, set()).add(method.fulfillment)
    return mapping


def load_sku_specs(session: Session, sku_ids: Iterable[str]) -> dict[str, SkuSpec]:
    ids = list(dict.fromkeys(sku_ids))
    if not ids:
        return {}
    rows = session.scalars(
        select(ProductSku)
        .where(ProductSku.id.in_(ids))
        .options(
            selectinload(ProductSku.product).selectinload(Product.category),
            selectinload(ProductSku.product).selectinload(Product.channel_rows),
            selectinload(ProductSku.product).selectinload(Product.images),
            selectinload(ProductSku.fulfillment_rows),
            selectinload(ProductSku.customizations).selectinload(CustomizationOption.choices),
        )
    ).all()
    specs: dict[str, SkuSpec] = {}
    for sku in rows:
        product = sku.product
        options = []
        for option in sku.customizations:
            if not option.is_active:
                continue
            choices = tuple(
                ChoiceSpec(
                    value=choice.value,
                    label=choice.label,
                    price_delta_cents=choice.price_delta_cents,
                    hint=choice.hint,
                )
                for choice in option.choices
            )
            options.append(
                OptionSpec(
                    key=option.option_key,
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
        specs[sku.id] = SkuSpec(
            sku_id=sku.id,
            product_id=product.id,
            product_slug=product.slug,
            product_name=product.name,
            product_category=product.category_id,
            sku_code=sku.code,
            spec_label=sku.spec_label,
            price_cents=sku.price_cents,
            image_key=sku.image_key,
            fulfillments=frozenset(row.fulfillment for row in sku.fulfillment_rows),
            max_per_order=sku.max_per_order,
            track_inventory=sku.track_inventory,
            is_active=sku.is_active,
            product_is_active=bool(product.is_active and product.category.is_active),
            product_channels=frozenset(row.channel for row in product.channel_rows),
            lead_time_days=product.lead_time_days,
            options=tuple(options),
            image_url=product_primary_image_url(product),
        )
    return specs


def _load_active_region(session: Session, region_id: str) -> DeliveryRegion | None:
    region = session.get(DeliveryRegion, region_id)
    if region is None or not region.is_active:
        return None
    return region


def _load_promotion(session: Session, channel: str) -> PromotionSpec | None:
    rule = session.scalar(
        select(PromotionRule).where(
            PromotionRule.channel == channel, PromotionRule.is_active.is_(True)
        )
    )
    if rule is None:
        return None
    return PromotionSpec(
        label=rule.label,
        threshold_cents=rule.threshold_cents,
        discount_cents=rule.discount_cents,
    )


def _line_out(line: QuoteLine) -> QuoteLineOut:
    return QuoteLineOut(
        sku_id=line.sku_id,
        product_slug=line.product_slug,
        product_name=line.product_name,
        sku_label=line.sku_label,
        image_key=line.image_key,
        image_url=line.image_url,
        quantity=line.quantity,
        base_price_cents=line.base_price_cents,
        unit_price_cents=line.unit_price_cents,
        line_total_cents=line.line_total_cents,
        customizations=[
            ResolvedCustomizationLineOut(
                option_id=c.option_id,
                label=c.label,
                value=c.value,
                display_value=c.display_value,
                price_delta_cents=c.price_delta_cents,
            )
            for c in line.customizations
        ],
        custom_summary=list(line.custom_summary),
    )


def build_quote_result(
    session: Session, draft: CheckoutDraft, *, now: datetime | None = None
) -> QuoteContext:
    current = now or clock.utcnow()
    if len(draft.items) > MAX_CART_LINES:
        raise validation_error(f"购物袋最多 {MAX_CART_LINES} 种商品，请分开下单", field="cart")

    methods = load_active_methods(session)
    channel_fulfillments = channel_fulfillments_map(methods)
    specs = load_sku_specs(session, [item.sku_id for item in draft.items])
    item_data = [
        CartItemData(sku_id=item.sku_id, quantity=item.quantity, customizations=item.customizations)
        for item in draft.items
    ]
    evaluation = evaluate_items(
        item_data,
        specs,
        channel=draft.channel,
        fulfillment=draft.fulfillment,
        channel_fulfillments=channel_fulfillments,
    )

    issues: list[QuoteIssue] = []
    method = methods.get(draft.fulfillment)
    fulfillment_allowed = method is not None and method.channel == draft.channel
    if not fulfillment_allowed:
        issues.append(
            QuoteIssue(
                "FULFILLMENT_INVALID",
                "当前销售通道不支持所选履约方式，请重新选择",
                field="fulfillment",
            )
        )
    issues.extend(evaluation.issues)

    resolved_region_id = draft.region_id or (draft.address.region_id if draft.address else None)
    region: DeliveryRegion | None = None
    shipping_fee_cents = 0
    shipping_label = "—"
    if draft.fulfillment == "pickup":
        shipping_fee_cents = method.shipping_fee_cents if method is not None else 0
        shipping_label = (
            method.shipping_label
            if method is not None and method.shipping_label
            else "到店自取 · 免配送费"
        )
    elif draft.fulfillment == "local_delivery":
        if not resolved_region_id:
            issues.append(
                QuoteIssue("REGION_REQUIRED", "请选择演示配送片区", field="regionId")
            )
            shipping_label = "选择演示片区后计算"
        else:
            region = _load_active_region(session, resolved_region_id)
            if region is None:
                issues.append(
                    QuoteIssue(
                        "REGION_INVALID", "所选演示配送片区无效，请重新选择", field="regionId"
                    )
                )
                shipping_label = "演示片区无效"
            else:
                shipping_fee_cents = region.fee_cents
                shipping_label = f"{region.name}配送费"
    elif draft.fulfillment == "express":
        shipping_fee_cents = method.shipping_fee_cents if method is not None else 0
        shipping_label = method.shipping_label if method is not None else ""

    _, items_subtotal_cents, customization_total_cents, _ = compute_totals(
        evaluation.lines, 0, 0
    )
    promotion = _load_promotion(session, draft.channel)
    discount_cents, discount_label, promotion_progress = compute_promotion(
        items_subtotal_cents, promotion
    )
    total_cents = max(0, items_subtotal_cents - discount_cents + shipping_fee_cents)

    slot_info: SlotInfo | None = None
    if not draft.slot_id:
        issues.append(
            QuoteIssue(
                "SLOT_REQUIRED",
                "请选择预计发货日" if draft.fulfillment == "express" else "请选择预约日期与时段",
                field="slot",
            )
        )
    elif fulfillment_allowed:
        today = clock.today_local(current)
        slots = get_slots(
            session,
            sku_ids=[item.sku_id for item in draft.items],
            fulfillment=draft.fulfillment,
            date_from=today,
            date_to=today + timedelta(days=6),
            region_id=region.id if region is not None else None,
            now=current,
        )
        found = next((slot for slot in slots if slot.id == draft.slot_id), None)
        if found is None:
            issues.append(
                QuoteIssue("SLOT_INVALID", "所选时段已失效，请重新选择日期与时段", field="slot")
            )
        else:
            slot_info = found
            if found.status != "open" or found.remaining < 1:
                if found.status == "full":
                    message = "所选时段已约满，请选择其他时段"
                elif found.status == "expired":
                    message = "所选时段已过期，请选择其他时段"
                elif found.status == "closed":
                    message = f"所选时段不可预约（{found.reason or '未开放'}），请选择其他时段"
                else:
                    message = "所选时段已不可预约，请选择其他时段"
                issues.append(QuoteIssue("SLOT_UNAVAILABLE", message, field="slot"))
            elif evaluation.total_quantity > 0 and found.remaining < evaluation.total_quantity:
                issues.append(
                    QuoteIssue(
                        "SLOT_UNAVAILABLE", "所选时段余量不足，请减少数量或选择其他时段", field="slot"
                    )
                )

    eligible = len(issues) == 0 and len(evaluation.lines) > 0
    quote = QuoteOut(
        channel=draft.channel,
        fulfillment=draft.fulfillment,
        lines=[_line_out(line) for line in evaluation.lines],
        item_count=sum(line.quantity for line in evaluation.lines),
        items_subtotal_cents=items_subtotal_cents,
        customization_total_cents=customization_total_cents,
        shipping_fee_cents=shipping_fee_cents,
        shipping_label=shipping_label,
        discount_cents=discount_cents,
        discount_label=discount_label,
        promotion_progress=PromotionProgressOut(
            label=promotion_progress.label,
            threshold_cents=promotion_progress.threshold_cents,
            discount_cents=promotion_progress.discount_cents,
            remaining_cents=promotion_progress.remaining_cents,
            unlocked=promotion_progress.unlocked,
        ),
        total_cents=total_cents,
        eligible=eligible,
        issues=[
            QuoteIssueOut(code=i.code, message=i.message, field=i.field, sku_id=i.sku_id)
            for i in issues
        ],
        computed_at=clock.iso_utc(current) or "",
    )
    return QuoteContext(
        quote=quote,
        issues=issues,
        lines=evaluation.lines,
        channel=draft.channel,
        fulfillment=draft.fulfillment,
        fulfillment_allowed=fulfillment_allowed,
        method=method,
        region=region,
        slot=slot_info,
        specs=specs,
        items_subtotal_cents=items_subtotal_cents,
        customization_total_cents=customization_total_cents,
        shipping_fee_cents=shipping_fee_cents,
        shipping_label=shipping_label,
        discount_cents=discount_cents,
        discount_label=discount_label,
        total_cents=total_cents,
    )


__all__ = [
    "PromotionProgress",
    "QuoteContext",
    "build_quote_result",
    "channel_fulfillments_map",
    "load_active_methods",
    "load_sku_specs",
    "pick_primary_issue",
]
