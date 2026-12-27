"""订单用例：创建（幂等 + 资格/价格/容量重校验 + 预占）、查询、取消。"""

from __future__ import annotations

import hashlib
import json
import secrets
import time as time_module
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session, selectinload

from app.core import clock
from app.core.config import get_settings
from app.core.errors import AppError, not_found, validation_error
from app.modules.checkout.domain import MAX_CART_LINES, pick_primary_issue
from app.modules.checkout.form_rules import (
    validate_city,
    validate_contact_name,
    validate_district,
    validate_express_detail,
    validate_local_detail,
    validate_phone,
)
from app.modules.checkout.schemas import CheckoutDraft
from app.modules.checkout.service import QuoteContext, build_quote_result
from app.modules.inventory_or_capacity.models import (
    Inventory,
    Setting,
    ShippingProvince,
    SkuDailyCapacity,
    SlotCapacity,
    Store,
)
from app.modules.orders.lifecycle import release_expired_holds_for_resources
from app.modules.orders.models import (
    IdempotencyRecord,
    Order,
    OrderAddress,
    OrderEvent,
    OrderLine,
    OrderLineCustomization,
    ResourceReservation,
)
from app.modules.orders.reservations import release_held_reservations
from app.modules.orders.schemas import (
    AdminOrderOut,
    ContactOut,
    FulfillmentInfoOut,
    OrderAmountsOut,
    OrderEventOut,
    OrderLineOut,
    OrderOut,
    ResolvedCustomizationOut,
)

ORDER_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
IDEMPOTENCY_SCOPE = "order_create"


def generate_order_no(now: datetime) -> str:
    local_now = clock.to_local(now)
    date_part = local_now.strftime("%y%m%d")
    suffix = "".join(secrets.choice(ORDER_ALPHABET) for _ in range(10))
    return f"XNWB-{date_part}-{suffix}"


def _order_load_options(include_events: bool = False):
    options = [
        selectinload(Order.address),
        selectinload(Order.lines).selectinload(OrderLine.customizations),
    ]
    if include_events:
        options.append(selectinload(Order.events))
    return options


def load_order_by_no(
    session: Session,
    order_no: str,
    *,
    customer_id: int | None = None,
    include_events: bool = False,
) -> Order | None:
    query = select(Order).where(Order.order_no == order_no).options(*_order_load_options(include_events))
    if customer_id is not None:
        query = query.where(Order.customer_id == customer_id)
    return session.scalars(query).unique().one_or_none()


def _line_out(line: OrderLine) -> OrderLineOut:
    return OrderLineOut(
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
            ResolvedCustomizationOut(
                option_id=c.option_key,
                label=c.label,
                value=c.value,
                display_value=c.display_value,
                price_delta_cents=c.price_delta_cents,
            )
            for c in line.customizations
        ],
        custom_summary=list(line.custom_summary or []),
    )


def serialize_order(order: Order) -> OrderOut:
    address = order.address
    fulfillment_info = FulfillmentInfoOut(
        channel=order.channel,
        fulfillment=order.fulfillment,
        label=address.fulfillment_label if address else "",
        slot_id=order.slot_id,
        date=order.slot_date.isoformat() if order.slot_date else None,
        date_label=address.date_label if address else None,
        time_label=address.time_label if address else None,
    )
    if order.fulfillment == "pickup":
        fulfillment_info.store_name = address.store_name if address else None
        fulfillment_info.store_address = address.store_address if address else None
    elif order.fulfillment == "local_delivery":
        fulfillment_info.region_id = order.region_id or (address.region_id if address else None)
        fulfillment_info.region_name = address.region_name if address else None
        fulfillment_info.address_text = address.address_text if address else None
    elif order.fulfillment == "express":
        fulfillment_info.address_text = address.address_text if address else None
        fulfillment_info.ship_note = address.ship_note if address else None

    return OrderOut(
        order_no=order.order_no,
        channel=order.channel,
        fulfillment=order.fulfillment,
        payment_status=order.payment_status,
        production_status=order.production_status,
        fulfillment_status=order.fulfillment_status,
        items=[_line_out(line) for line in order.lines],
        amounts=OrderAmountsOut(
            items_subtotal_cents=order.items_subtotal_cents,
            customization_total_cents=order.customization_total_cents,
            shipping_fee_cents=order.shipping_fee_cents,
            shipping_label=order.shipping_label,
            discount_cents=order.discount_cents,
            discount_label=order.discount_label,
            total_cents=order.total_cents,
        ),
        contact=ContactOut(
            name=address.contact_name if address else "",
            phone=address.contact_phone if address else "",
        ),
        fulfillment_info=fulfillment_info,
        cancel_policy=order.cancel_policy,
        created_at=clock.iso_utc(order.created_at) or "",
        updated_at=clock.iso_utc(order.updated_at) or "",
        paid_at=clock.iso_utc(order.paid_at),
        cancelled_at=clock.iso_utc(order.cancelled_at),
        client_request_id=order.client_request_id,
        reservation_expires_at=clock.iso_utc(order.reservation_expires_at),
        cancel_reason=order.cancel_reason,
        shipped_at=clock.iso_utc(order.shipped_at),
        completed_at=clock.iso_utc(order.completed_at),
        tracking_company=order.tracking_company,
        tracking_no=order.tracking_no,
    )


def serialize_admin_order(order: Order, customer_public_id: str) -> AdminOrderOut:
    base = serialize_order(order).model_dump()
    events = [
        OrderEventOut(
            id=event.id,
            event_type=event.event_type,
            actor_type=event.actor_type,
            actor_id=event.actor_id,
            payload=event.payload,
            created_at=clock.iso_utc(event.created_at) or "",
        )
        for event in sorted(order.events, key=lambda e: e.id)
    ]
    return AdminOrderOut(**base, customer_id=customer_public_id, events=events)


def _request_hash(draft: CheckoutDraft) -> str:
    payload = draft.model_dump(mode="json", by_alias=True, exclude={"client_request_id"})
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _find_idempotent_order_no(session: Session, customer_id: int, key: str) -> str | None:
    record = session.scalar(
        select(IdempotencyRecord).where(
            IdempotencyRecord.customer_id == customer_id,
            IdempotencyRecord.scope == IDEMPOTENCY_SCOPE,
            IdempotencyRecord.request_key == key,
        )
    )
    return record.order_no if record is not None else None


def _is_retryable_lock_error(exc: OperationalError) -> bool:
    args = getattr(exc.orig, "args", ()) or ()
    code = args[0] if args else None
    if code in (1205, 1213):
        return True
    text = str(exc.orig).lower()
    return "deadlock" in text or "lock wait timeout" in text


def _validate_contact(draft: CheckoutDraft) -> tuple[str, str]:
    name = ((draft.contact.name if draft.contact else None) or "").strip()
    phone = ((draft.contact.phone if draft.contact else None) or "").strip()
    name_error = validate_contact_name(name)
    if name_error:
        raise validation_error(name_error, field="contactName")
    phone_error = validate_phone(phone)
    if phone_error:
        raise validation_error(phone_error, field="contactPhone")
    return name, phone


def _validate_express_province(session: Session, province: str) -> None:
    if not province:
        raise validation_error("请选择省份", field="province")
    allowed = session.scalar(
        select(ShippingProvince.id).where(
            ShippingProvince.name == province, ShippingProvince.is_active.is_(True)
        )
    )
    if allowed is None:
        raise validation_error("所选省份暂不支持配送", field="province")


def _build_address_snapshot(
    session: Session, draft: CheckoutDraft, ctx: QuoteContext, slot
) -> tuple[dict, str | None]:
    address = draft.address
    date_label = clock.date_with_weekday_cn(slot.date)
    if draft.fulfillment == "express":
        time_label = "预计发货日（非到达日）"
    else:
        time_label = f"{slot.start}–{slot.end}"

    store: Store | None = None
    if draft.fulfillment in ("pickup", "local_delivery"):
        store = session.scalar(
            select(Store).where(Store.is_active.is_(True)).order_by(Store.id).limit(1)
        )
        if store is None:
            raise validation_error("门店信息尚未配置，暂时无法下单", field="fulfillment")

    snapshot: dict = {
        "region_id": None,
        "region_name": None,
        "province": None,
        "city": None,
        "district": None,
        "detail": None,
        "address_text": None,
        "fulfillment_label": ctx.method.label if ctx.method else draft.fulfillment,
        "date_label": date_label,
        "time_label": time_label,
        "store_name": None,
        "store_address": None,
        "ship_note": None,
    }

    if draft.fulfillment == "pickup":
        assert store is not None
        snapshot["store_name"] = store.name
        snapshot["store_address"] = store.address
        return snapshot, store.id

    if draft.fulfillment == "local_delivery":
        assert store is not None
        assert ctx.region is not None
        detail = ((address.detail if address else None) or "").strip()
        detail_error = validate_local_detail(detail)
        if detail_error:
            raise validation_error(detail_error, field="localDetail")
        city_label = store.city_label or ""
        address_text = (
            f"{city_label} · {ctx.region.name} · {detail}"
            if city_label
            else f"{ctx.region.name} · {detail}"
        )
        snapshot.update(
            region_id=ctx.region.id,
            region_name=ctx.region.name,
            province=(address.province if address else None),
            city=(address.city if address else None),
            district=(address.district if address else None),
            detail=detail,
            address_text=address_text,
        )
        return snapshot, store.id

    # 全国寄送
    province = ((address.province if address else None) or "").strip()
    city = ((address.city if address else None) or "").strip()
    district = ((address.district if address else None) or "").strip()
    detail = ((address.detail if address else None) or "").strip()
    _validate_express_province(session, province)
    city_error = validate_city(city)
    if city_error:
        raise validation_error(city_error, field="city")
    district_error = validate_district(district)
    if district_error:
        raise validation_error(district_error, field="district")
    detail_error = validate_express_detail(detail)
    if detail_error:
        raise validation_error(detail_error, field="expressDetail")
    snapshot.update(
        province=province,
        city=city,
        district=district,
        detail=detail,
        address_text=f"{province} {city} {district} {detail}",
        ship_note=ctx.method.ship_note if ctx.method else None,
    )
    return snapshot, None


def _reserve_resources(session: Session, order: Order, ctx: QuoteContext, now: datetime) -> None:
    """在事务内对时段、SKU 日产能、库存做原子预占。"""
    slot = ctx.slot
    assert slot is not None and slot.slot_capacity_id is not None
    total_qty = sum(line.quantity for line in ctx.lines)
    sku_qty: dict[str, int] = {}
    for line in ctx.lines:
        sku_qty[line.sku_id] = sku_qty.get(line.sku_id, 0) + line.quantity
    sku_ids = sorted(sku_qty.keys())

    daily_rows = list(
        session.scalars(
            select(SkuDailyCapacity).where(
                SkuDailyCapacity.capacity_date == slot.date,
                SkuDailyCapacity.fulfillment == ctx.fulfillment,
                SkuDailyCapacity.sku_id.in_(sku_ids),
            )
        ).all()
    )
    daily_map = {row.sku_id: row for row in daily_rows}
    if any(sku not in daily_map for sku in sku_ids):
        raise AppError("SLOT_UNAVAILABLE", "所选时段已不可预约，请选择其他时段", field="slot")
    daily_ids = [daily_map[sku].id for sku in sku_ids]

    inv_skus = sorted({line.sku_id for line in ctx.lines if line.track_inventory})
    if inv_skus:
        existing_inv = set(
            session.scalars(select(Inventory.sku_id).where(Inventory.sku_id.in_(inv_skus))).all()
        )
        for sku_id in inv_skus:
            if sku_id not in existing_inv:
                sku_name = ctx.specs[sku_id].product_name
                raise AppError(
                    "ITEM_UNAVAILABLE",
                    f"「{sku_name}」库存不足，请减少数量或选择其他商品",
                    field=f"item:{sku_id}",
                    details={"skuId": sku_id},
                )
    else:
        existing_inv = set()

    release_expired_holds_for_resources(
        session,
        slot_capacity_ids=[slot.slot_capacity_id],
        sku_daily_capacity_ids=daily_ids,
        inventory_sku_ids=inv_skus,
        now=now,
    )

    slot_row = session.scalar(
        select(SlotCapacity)
        .where(SlotCapacity.id == slot.slot_capacity_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    daily_rows = list(
        session.scalars(
            select(SkuDailyCapacity)
            .where(SkuDailyCapacity.id.in_(daily_ids))
            .order_by(SkuDailyCapacity.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
    )
    daily_map = {row.sku_id: row for row in daily_rows}
    inv_rows = (
        list(
            session.scalars(
                select(Inventory)
                .where(Inventory.sku_id.in_(inv_skus))
                .order_by(Inventory.sku_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            ).all()
        )
        if inv_skus
        else []
    )
    inv_map = {row.sku_id: row for row in inv_rows}

    reduction = (
        ctx.region.capacity_reduction
        if ctx.fulfillment == "local_delivery" and ctx.region is not None
        else 0
    )
    if (
        slot_row is None
        or slot_row.is_closed
        or slot_row.capacity - reduction - slot_row.reserved_quantity - slot_row.confirmed_quantity
        < total_qty
    ):
        raise AppError(
            "SLOT_UNAVAILABLE", "所选时段名额刚刚被约满，请选择其他时段", field="slot"
        )
    for sku_id in sku_ids:
        row = daily_map.get(sku_id)
        if (
            row is None
            or row.is_closed
            or row.total_quantity - row.reserved_quantity - row.confirmed_quantity
            < sku_qty[sku_id]
        ):
            raise AppError(
                "SLOT_UNAVAILABLE", "所选时段名额不足，请减少数量或选择其他时段", field="slot"
            )
    for sku_id in inv_skus:
        inv = inv_map.get(sku_id)
        if (
            inv is None
            or inv.stock_quantity - inv.reserved_quantity - inv.sold_quantity < sku_qty[sku_id]
        ):
            sku_name = ctx.specs[sku_id].product_name
            raise AppError(
                "ITEM_UNAVAILABLE",
                f"「{sku_name}」库存不足，请减少数量或选择其他商品",
                field=f"item:{sku_id}",
                details={"skuId": sku_id},
            )

    # 行锁已持有，再使用条件更新作为数据库层原子保护
    result = session.execute(
        update(SlotCapacity)
        .where(
            SlotCapacity.id == slot_row.id,
            SlotCapacity.is_closed.is_(False),
            (SlotCapacity.reserved_quantity + SlotCapacity.confirmed_quantity)
            <= (SlotCapacity.capacity - reduction - total_qty),
        )
        .values(reserved_quantity=SlotCapacity.reserved_quantity + total_qty)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        raise AppError(
            "SLOT_UNAVAILABLE", "所选时段名额刚刚被约满，请选择其他时段", field="slot"
        )

    for sku_id in sku_ids:
        row = daily_map[sku_id]
        result = session.execute(
            update(SkuDailyCapacity)
            .where(
                SkuDailyCapacity.id == row.id,
                SkuDailyCapacity.is_closed.is_(False),
                (SkuDailyCapacity.reserved_quantity + SkuDailyCapacity.confirmed_quantity)
                <= (SkuDailyCapacity.total_quantity - sku_qty[sku_id]),
            )
            .values(reserved_quantity=SkuDailyCapacity.reserved_quantity + sku_qty[sku_id])
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            raise AppError(
                "SLOT_UNAVAILABLE", "所选时段名额不足，请减少数量或选择其他时段", field="slot"
            )

    for sku_id in inv_skus:
        result = session.execute(
            update(Inventory)
            .where(
                Inventory.sku_id == sku_id,
                (Inventory.reserved_quantity + Inventory.sold_quantity)
                <= (Inventory.stock_quantity - sku_qty[sku_id]),
            )
            .values(reserved_quantity=Inventory.reserved_quantity + sku_qty[sku_id])
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            sku_name = ctx.specs[sku_id].product_name
            raise AppError(
                "ITEM_UNAVAILABLE",
                f"「{sku_name}」库存不足，请减少数量或选择其他商品",
                field=f"item:{sku_id}",
                details={"skuId": sku_id},
            )

    expires_at = order.reservation_expires_at
    assert expires_at is not None
    reservations = [
        ResourceReservation(
            order_id=order.id,
            slot_capacity_id=slot_row.id,
            quantity=total_qty,
            status="held",
            expires_at=expires_at,
        )
    ]
    for sku_id in sku_ids:
        reservations.append(
            ResourceReservation(
                order_id=order.id,
                sku_daily_capacity_id=daily_map[sku_id].id,
                quantity=sku_qty[sku_id],
                status="held",
                expires_at=expires_at,
            )
        )
    for sku_id in inv_skus:
        reservations.append(
            ResourceReservation(
                order_id=order.id,
                inventory_sku_id=sku_id,
                quantity=sku_qty[sku_id],
                status="held",
                expires_at=expires_at,
            )
        )
    session.add_all(reservations)
    session.flush()


def _create_order_tx(
    session: Session,
    draft: CheckoutDraft,
    *,
    customer_id: int,
    customer_public_id: str,
    order_no: str,
    request_hash: str,
    now: datetime,
) -> str:
    settings = get_settings()
    with session.begin():
        idem_record: IdempotencyRecord | None = None
        if draft.client_request_id:
            idem_record = IdempotencyRecord(
                customer_id=customer_id,
                scope=IDEMPOTENCY_SCOPE,
                request_key=draft.client_request_id,
                request_hash=request_hash,
                order_no=order_no,
            )
            session.add(idem_record)
            # 并发重复请求会在此处被唯一约束挡住（等待先到事务提交后抛 IntegrityError）
            session.flush()

        if draft.agreement_accepted is not True:
            raise validation_error("请先阅读并勾选同意下单说明", field="agreement")

        contact_name, contact_phone = _validate_contact(draft)

        ctx = build_quote_result(session, draft, now=now)
        if ctx.issues:
            primary = pick_primary_issue(ctx.issues)
            if primary is not None:
                raise AppError(
                    primary.code,
                    primary.message,
                    field=primary.field,
                    details={"skuId": primary.sku_id} if primary.sku_id else None,
                )
            raise validation_error("订单校验未通过，请检查后重试")
        if not ctx.quote.eligible or ctx.slot is None or ctx.slot.slot_capacity_id is None:
            raise validation_error("订单校验未通过，请检查后重试")
        assert ctx.method is not None

        address_snapshot, store_id = _build_address_snapshot(session, draft, ctx, ctx.slot)
        setting = session.get(Setting, "cancel_policy_full")
        cancel_policy = setting.value if setting is not None else ""

        now_naive = clock.to_utc_naive(now)
        expires_at = clock.to_utc_naive(
            now + timedelta(minutes=settings.order_reservation_minutes)
        )

        order = Order(
            order_no=order_no,
            customer_id=customer_id,
            client_request_id=draft.client_request_id,
            channel=draft.channel,
            fulfillment=draft.fulfillment,
            payment_status="unpaid",
            production_status="pending",
            fulfillment_status="unfulfilled",
            items_subtotal_cents=ctx.items_subtotal_cents,
            customization_total_cents=ctx.customization_total_cents,
            shipping_fee_cents=ctx.shipping_fee_cents,
            shipping_label=ctx.shipping_label,
            discount_cents=ctx.discount_cents,
            discount_label=ctx.discount_label,
            total_cents=ctx.total_cents,
            slot_id=ctx.slot.id,
            slot_date=ctx.slot.date,
            slot_start=ctx.slot.start,
            slot_end=ctx.slot.end,
            region_id=ctx.region.id if ctx.region is not None else None,
            store_id=store_id,
            cancel_policy=cancel_policy,
            reservation_expires_at=expires_at,
            created_at=now_naive,
            updated_at=now_naive,
        )
        session.add(order)
        session.flush()

        session.add(
            OrderAddress(
                order_id=order.id,
                contact_name=contact_name,
                contact_phone=contact_phone,
                **address_snapshot,
            )
        )
        for line_no, line in enumerate(ctx.lines, start=1):
            order_line = OrderLine(
                order_id=order.id,
                line_no=line_no,
                sku_id=line.sku_id,
                product_id=line.product_id,
                product_slug=line.product_slug,
                product_name=line.product_name,
                sku_label=line.sku_label,
                image_key=line.image_key,
                image_url=line.image_url,
                quantity=line.quantity,
                base_price_cents=line.base_price_cents,
                unit_price_cents=line.unit_price_cents,
                line_total_cents=line.line_total_cents,
                custom_summary=list(line.custom_summary),
            )
            session.add(order_line)
            session.flush()
            for index, custom in enumerate(line.customizations, start=1):
                session.add(
                    OrderLineCustomization(
                        order_line_id=order_line.id,
                        sort_order=index,
                        option_key=custom.option_id,
                        label=custom.label,
                        value=custom.value,
                        display_value=custom.display_value,
                        price_delta_cents=custom.price_delta_cents,
                    )
                )

        _reserve_resources(session, order, ctx, now)

        if idem_record is not None:
            idem_record.order_id = order.id
        session.add(
            OrderEvent(
                order_id=order.id,
                event_type="order_created",
                actor_type="customer",
                actor_id=customer_public_id,
                payload={"orderNo": order.order_no, "totalCents": order.total_cents},
            )
        )
        session.flush()
    return order_no


def create_order(
    session: Session,
    draft: CheckoutDraft,
    *,
    customer_id: int,
    customer_public_id: str,
    now: datetime | None = None,
) -> OrderOut:
    current = now or clock.utcnow()
    if len(draft.items) > MAX_CART_LINES:
        raise validation_error(f"购物袋最多 {MAX_CART_LINES} 种商品，请分开下单", field="cart")
    request_hash = _request_hash(draft)
    attempts = 0
    order_no = generate_order_no(current)
    while True:
        attempts += 1
        try:
            created_order_no = _create_order_tx(
                session,
                draft,
                customer_id=customer_id,
                customer_public_id=customer_public_id,
                order_no=order_no,
                request_hash=request_hash,
                now=current,
            )
            break
        except IntegrityError:
            session.rollback()
            if draft.client_request_id:
                existing_no = _find_idempotent_order_no(
                    session, customer_id, draft.client_request_id
                )
                if existing_no:
                    existing = load_order_by_no(session, existing_no, customer_id=customer_id)
                    if existing is not None:
                        return serialize_order(existing)
            if attempts >= 3:
                raise
            order_no = generate_order_no(current)
        except OperationalError as exc:
            session.rollback()
            if attempts < 4 and _is_retryable_lock_error(exc):
                time_module.sleep(0.02 * attempts)
                order_no = generate_order_no(current)
                continue
            raise

    order = load_order_by_no(session, created_order_no, customer_id=customer_id)
    if order is None:
        raise not_found("订单创建后未能读取", field="orderNo")
    return serialize_order(order)


def get_customer_order(session: Session, *, order_no: str, customer_id: int) -> OrderOut:
    order = load_order_by_no(session, order_no, customer_id=customer_id)
    if order is None:
        raise not_found("没有找到这笔订单，它可能不存在或已失效", field="orderNo")
    return serialize_order(order)


def list_customer_orders(session: Session, *, customer_id: int) -> list[OrderOut]:
    orders = (
        session.scalars(
            select(Order)
            .where(Order.customer_id == customer_id)
            .options(*_order_load_options())
            .order_by(Order.created_at.desc(), Order.id.desc())
        )
        .unique()
        .all()
    )
    return [serialize_order(order) for order in orders]


def cancel_order(
    session: Session,
    *,
    order_no: str,
    customer_id: int,
    customer_public_id: str,
    now: datetime | None = None,
) -> OrderOut:
    current = now or clock.utcnow()
    now_naive = clock.to_utc_naive(current)
    with session.begin():
        order = session.scalar(
            select(Order)
            .where(Order.order_no == order_no, Order.customer_id == customer_id)
            .with_for_update()
        )
        if order is None:
            raise not_found("没有找到这笔订单，它可能不存在或已失效", field="orderNo")
        if order.fulfillment_status == "cancelled" or order.payment_status == "refunded":
            raise AppError("ORDER_CANCELLED", "订单已经取消，无需重复操作", field="order")
        if order.payment_status != "unpaid":
            raise AppError(
                "CANNOT_CANCEL", "已支付订单暂不支持在线取消或退款", field="order"
            )
        released = release_held_reservations(session, order.id, now_naive)
        order.production_status = "cancelled"
        order.fulfillment_status = "cancelled"
        order.cancel_reason = "customer"
        order.cancelled_at = now_naive
        order.updated_at = now_naive
        session.add(
            OrderEvent(
                order_id=order.id,
                event_type="order_cancelled",
                actor_type="customer",
                actor_id=customer_public_id,
                payload={"releasedReservations": released},
            )
        )
        session.flush()
    reloaded = load_order_by_no(session, order_no, customer_id=customer_id)
    assert reloaded is not None
    return serialize_order(reloaded)
