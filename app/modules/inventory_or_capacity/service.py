"""容量、库存与可预约时段服务。

- 真实容量来自 slot_capacities / sku_daily_capacities / inventory 三张表；
- 读取时会把「已过期但尚未被 worker 清理」的 held 预占从余量中扣除；
- 下单写入时通过行锁 + 条件更新原子预占。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core import clock
from app.core.errors import AppError, validation_error
from app.modules.catalog.models import Product, ProductSku, SkuFulfillment
from app.modules.inventory_or_capacity.models import (
    BusinessCalendar,
    CalendarException,
    DeliveryRegion,
    FulfillmentMethod,
    Inventory,
    SkuDailyCapacity,
    SlotCapacity,
    SlotTemplate,
)
from app.modules.inventory_or_capacity.schemas import (
    AvailabilitySlotOut,
    InventoryOut,
    SkuDailyCapacityOut,
    SlotCapacityOut,
)
from app.modules.orders.models import ResourceReservation

FULFILLMENTS = ("pickup", "local_delivery", "express")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DEFAULT_WINDOW_DAYS = 7
MAX_RANGE_DAYS = 30


@dataclass(frozen=True)
class SlotInfo:
    id: str
    date: date
    start: str
    end: str
    label: str
    capacity: int
    remaining: int
    status: str
    reason: str | None
    slot_capacity_id: int | None


def parse_date_param(value: str, field: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise validation_error("日期格式应为 YYYY-MM-DD", field=field)
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise validation_error("日期格式应为 YYYY-MM-DD", field=field) from exc


def normalize_sku_ids(raw: Sequence[str] | None) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for item in raw or []:
        for part in str(item).split(","):
            value = part.strip()
            if value and value not in seen:
                seen.add(value)
                result.append(value)
    if len(result) > 50:
        raise validation_error("单次最多查询 50 个 SKU", field="skuIds")
    return result


def _expired_held_by(
    session: Session, column, ids: Sequence[int] | Sequence[str], now_naive: datetime
) -> dict:
    if not ids:
        return {}
    rows = session.execute(
        select(column, func.coalesce(func.sum(ResourceReservation.quantity), 0))
        .where(
            ResourceReservation.status == "held",
            ResourceReservation.expires_at <= now_naive,
            column.in_(list(ids)),
        )
        .group_by(column)
    ).all()
    return {key: int(total) for key, total in rows if key is not None}


def get_slots(
    session: Session,
    *,
    sku_ids: Sequence[str],
    fulfillment: str,
    date_from: date | None = None,
    date_to: date | None = None,
    region_id: str | None = None,
    now: datetime | None = None,
) -> list[SlotInfo]:
    if fulfillment not in FULFILLMENTS:
        raise validation_error("未知的履约方式", field="fulfillment")
    method = session.get(FulfillmentMethod, fulfillment)
    if method is None or not method.is_active:
        raise validation_error("该履约方式暂不可用", field="fulfillment")

    current = now or clock.utcnow()
    now_local = clock.to_local(current)
    now_naive = clock.to_utc_naive(current)
    today = now_local.date()

    start_date = date_from or today
    end_date = date_to or (start_date + timedelta(days=DEFAULT_WINDOW_DAYS - 1))
    if end_date < start_date:
        raise validation_error("日期区间无效", field="to")
    if (end_date - start_date).days > MAX_RANGE_DAYS:
        raise validation_error("日期区间过长", field="to")

    reduction = 0
    region: DeliveryRegion | None = None
    if fulfillment == "local_delivery" and region_id:
        region = session.get(DeliveryRegion, region_id)
        if region is None or not region.is_active:
            raise AppError(
                "REGION_INVALID", "所选演示配送片区无效，请重新选择", field="regionId"
            )
        reduction = region.capacity_reduction

    normalized_sku_ids = normalize_sku_ids(sku_ids)
    templates = list(
        session.scalars(
            select(SlotTemplate)
            .where(SlotTemplate.fulfillment == fulfillment, SlotTemplate.is_active.is_(True))
            .order_by(SlotTemplate.sort_order, SlotTemplate.id)
        ).all()
    )

    lead_days = 0
    relevant_skus: list[ProductSku] = []
    if normalized_sku_ids:
        lead_days = int(
            session.scalar(
                select(func.coalesce(func.max(Product.lead_time_days), 0))
                .select_from(ProductSku)
                .join(Product, ProductSku.product_id == Product.id)
                .where(
                    ProductSku.id.in_(normalized_sku_ids),
                    ProductSku.is_active.is_(True),
                    Product.is_active.is_(True),
                )
            )
            or 0
        )
        relevant_skus = list(
            session.scalars(
                select(ProductSku)
                .join(Product, ProductSku.product_id == Product.id)
                .join(SkuFulfillment, SkuFulfillment.sku_id == ProductSku.id)
                .where(
                    ProductSku.id.in_(normalized_sku_ids),
                    ProductSku.is_active.is_(True),
                    Product.is_active.is_(True),
                    SkuFulfillment.fulfillment == fulfillment,
                )
            ).unique().all()
        )

    slot_rows = list(
        session.scalars(
            select(SlotCapacity).where(
                SlotCapacity.slot_date >= start_date,
                SlotCapacity.slot_date <= end_date,
                SlotCapacity.fulfillment == fulfillment,
            )
        ).all()
    )
    slot_map = {(r.slot_date, r.start_time, r.end_time): r for r in slot_rows}
    expired_slots = _expired_held_by(
        session, ResourceReservation.slot_capacity_id, [r.id for r in slot_rows], now_naive
    )

    sku_ids_for_capacity = [sku.id for sku in relevant_skus]
    daily_rows = (
        list(
            session.scalars(
                select(SkuDailyCapacity).where(
                    SkuDailyCapacity.capacity_date >= start_date,
                    SkuDailyCapacity.capacity_date <= end_date,
                    SkuDailyCapacity.fulfillment == fulfillment,
                    SkuDailyCapacity.sku_id.in_(sku_ids_for_capacity),
                )
            ).all()
        )
        if sku_ids_for_capacity
        else []
    )
    daily_map = {(r.capacity_date, r.sku_id): r for r in daily_rows}
    expired_daily = _expired_held_by(
        session, ResourceReservation.sku_daily_capacity_id, [r.id for r in daily_rows], now_naive
    )

    inventory_skus = [sku.id for sku in relevant_skus if sku.track_inventory]
    inventory_map = (
        {
            row.sku_id: row
            for row in session.scalars(select(Inventory).where(Inventory.sku_id.in_(inventory_skus))).all()
        }
        if inventory_skus
        else {}
    )
    expired_inventory = _expired_held_by(
        session, ResourceReservation.inventory_sku_id, inventory_skus, now_naive
    )

    channel = method.channel
    calendar_map = {
        row.weekday: row
        for row in session.scalars(
            select(BusinessCalendar).where(BusinessCalendar.channel == channel)
        ).all()
    }
    exceptions_map = {
        row.calendar_date: row
        for row in session.scalars(
            select(CalendarException).where(
                CalendarException.channel == channel,
                CalendarException.calendar_date >= start_date,
                CalendarException.calendar_date <= end_date,
            )
        ).all()
    }

    earliest_date = today + timedelta(days=lead_days)
    slots: list[SlotInfo] = []
    total_days = (end_date - start_date).days + 1
    for offset in range(total_days):
        day = start_date + timedelta(days=offset)
        weekday = clock.weekday_index_sunday_first(day)
        calendar_row = calendar_map.get(weekday)
        exception = exceptions_map.get(day)

        for template in templates:
            row = slot_map.get((day, template.start_time, template.end_time))
            capacity_eff = max(0, row.capacity - reduction) if row is not None else 0
            remaining = 0
            status = "open"
            reason: str | None = None

            if day < today or (
                day == today
                and template.end_time
                and clock.combine_local(day, template.end_time) <= now_local
            ):
                status, reason = "expired", "时段已过期"
            elif day < earliest_date:
                status = "closed"
                reason = f"需提前 {lead_days} 天预订" if lead_days > 0 else "暂未开放预订"
            elif exception is not None and not exception.is_open:
                status, reason = "closed", exception.reason or "当日暂停营业"
            elif calendar_row is not None and not calendar_row.is_open:
                status, reason = "closed", calendar_row.reason or "当日不营业"
            elif row is None:
                status, reason = "closed", "未开放"
            elif row.is_closed:
                status, reason = "closed", row.reason or "暂停预约"
            else:
                closed_reason: str | None = None
                slot_remaining = (
                    row.capacity
                    - reduction
                    - row.reserved_quantity
                    - row.confirmed_quantity
                    + expired_slots.get(row.id, 0)
                )
                remaining = max(0, slot_remaining)
                for sku in relevant_skus:
                    daily = daily_map.get((day, sku.id))
                    if daily is None:
                        closed_reason = "未开放"
                        break
                    if daily.is_closed:
                        closed_reason = daily.reason or "暂停预约"
                        break
                    daily_remaining = (
                        daily.total_quantity
                        - daily.reserved_quantity
                        - daily.confirmed_quantity
                        + expired_daily.get(daily.id, 0)
                    )
                    if daily_remaining < remaining:
                        remaining = daily_remaining
                    if sku.track_inventory:
                        inventory = inventory_map.get(sku.id)
                        if inventory is None:
                            closed_reason = "未开放"
                            break
                        inventory_remaining = (
                            inventory.stock_quantity
                            - inventory.reserved_quantity
                            - inventory.sold_quantity
                            + expired_inventory.get(sku.id, 0)
                        )
                        if inventory_remaining < remaining:
                            remaining = inventory_remaining
                if closed_reason is not None:
                    status, reason, remaining = "closed", closed_reason, 0
                else:
                    remaining = max(0, remaining)
                    if remaining < 1:
                        status, reason, remaining = "full", "已约满", 0
                    else:
                        status = "open"

            start = template.start_time
            slot_id = f"{day.isoformat()}_{start.replace(':', '') if start else 'ship'}"
            slots.append(
                SlotInfo(
                    id=slot_id,
                    date=day,
                    start=start,
                    end=template.end_time,
                    label=template.label,
                    capacity=capacity_eff,
                    remaining=remaining,
                    status=status,
                    reason=reason,
                    slot_capacity_id=row.id if row is not None else None,
                )
            )
    return slots


def serialize_slot(slot: SlotInfo) -> AvailabilitySlotOut:
    return AvailabilitySlotOut(
        id=slot.id,
        date=slot.date.isoformat(),
        start=slot.start,
        end=slot.end,
        label=slot.label,
        capacity=slot.capacity,
        remaining=slot.remaining,
        status=slot.status,
        reason=slot.reason,
    )


# ---------------------------------------------------------------------------
# 后台容量维护
# ---------------------------------------------------------------------------


def _validate_bulk_range(date_from: str, date_to: str) -> tuple[date, date]:
    start = parse_date_param(date_from, "dateFrom")
    end = parse_date_param(date_to, "dateTo")
    if end < start:
        raise validation_error("日期区间无效", field="dateTo")
    if (end - start).days > 90:
        raise validation_error("单次最多维护 91 天容量", field="dateTo")
    return start, end


def upsert_slot_capacities(
    session: Session,
    *,
    date_from: str,
    date_to: str,
    fulfillment: str,
    start_time: str,
    end_time: str,
    capacity: int,
    is_closed: bool = False,
    reason: str | None = None,
) -> int:
    start, end = _validate_bulk_range(date_from, date_to)
    if fulfillment not in FULFILLMENTS:
        raise validation_error("未知的履约方式", field="fulfillment")
    template = session.scalar(
        select(SlotTemplate).where(
            SlotTemplate.fulfillment == fulfillment,
            SlotTemplate.start_time == start_time,
            SlotTemplate.end_time == end_time,
        )
    )
    if template is None:
        raise validation_error("未找到对应的时段模板", field="startTime")
    if capacity < 0:
        raise validation_error("容量不能为负数", field="capacity")
    changed = 0
    day = start
    while day <= end:
        row = session.scalar(
            select(SlotCapacity)
            .where(
                SlotCapacity.slot_date == day,
                SlotCapacity.fulfillment == fulfillment,
                SlotCapacity.start_time == start_time,
                SlotCapacity.end_time == end_time,
            )
            .with_for_update()
        )
        if row is None:
            session.add(
                SlotCapacity(
                    slot_date=day,
                    fulfillment=fulfillment,
                    start_time=start_time,
                    end_time=end_time,
                    capacity=capacity,
                    is_closed=is_closed,
                    reason=reason,
                )
            )
        else:
            if capacity < row.reserved_quantity + row.confirmed_quantity:
                raise validation_error("容量不能小于已预占与已确认数量之和", field="capacity")
            row.capacity = capacity
            row.is_closed = is_closed
            row.reason = reason
        changed += 1
        day += timedelta(days=1)
    return changed


def list_slot_capacities(
    session: Session, *, date_from: str, date_to: str, fulfillment: str | None = None
) -> list[SlotCapacityOut]:
    start, end = _validate_bulk_range(date_from, date_to)
    query = select(SlotCapacity).where(
        SlotCapacity.slot_date >= start, SlotCapacity.slot_date <= end
    )
    if fulfillment:
        query = query.where(SlotCapacity.fulfillment == fulfillment)
    rows = session.scalars(
        query.order_by(SlotCapacity.slot_date, SlotCapacity.fulfillment, SlotCapacity.start_time)
    ).all()
    return [
        SlotCapacityOut(
            id=r.id,
            slot_date=r.slot_date.isoformat(),
            fulfillment=r.fulfillment,
            start_time=r.start_time,
            end_time=r.end_time,
            capacity=r.capacity,
            reserved_quantity=r.reserved_quantity,
            confirmed_quantity=r.confirmed_quantity,
            is_closed=r.is_closed,
            reason=r.reason,
        )
        for r in rows
    ]


def upsert_sku_daily_capacities(
    session: Session,
    *,
    date_from: str,
    date_to: str,
    sku_id: str,
    fulfillment: str,
    total_quantity: int,
    is_closed: bool = False,
    reason: str | None = None,
) -> int:
    start, end = _validate_bulk_range(date_from, date_to)
    if fulfillment not in FULFILLMENTS:
        raise validation_error("未知的履约方式", field="fulfillment")
    sku = session.get(ProductSku, sku_id)
    if sku is None:
        raise validation_error("SKU 不存在", field="skuId")
    if not any(row.fulfillment == fulfillment for row in sku.fulfillment_rows):
        raise validation_error("该 SKU 不支持所选履约方式", field="fulfillment")
    if total_quantity < 0:
        raise validation_error("产能不能为负数", field="totalQuantity")
    changed = 0
    day = start
    while day <= end:
        row = session.scalar(
            select(SkuDailyCapacity)
            .where(
                SkuDailyCapacity.capacity_date == day,
                SkuDailyCapacity.sku_id == sku_id,
                SkuDailyCapacity.fulfillment == fulfillment,
            )
            .with_for_update()
        )
        if row is None:
            session.add(
                SkuDailyCapacity(
                    capacity_date=day,
                    sku_id=sku_id,
                    fulfillment=fulfillment,
                    total_quantity=total_quantity,
                    is_closed=is_closed,
                    reason=reason,
                )
            )
        else:
            if total_quantity < row.reserved_quantity + row.confirmed_quantity:
                raise validation_error("产能不能小于已预占与已确认数量之和", field="totalQuantity")
            row.total_quantity = total_quantity
            row.is_closed = is_closed
            row.reason = reason
        changed += 1
        day += timedelta(days=1)
    return changed


def list_sku_daily_capacities(
    session: Session, *, date_from: str, date_to: str, sku_id: str | None = None
) -> list[SkuDailyCapacityOut]:
    start, end = _validate_bulk_range(date_from, date_to)
    query = select(SkuDailyCapacity).where(
        SkuDailyCapacity.capacity_date >= start, SkuDailyCapacity.capacity_date <= end
    )
    if sku_id:
        query = query.where(SkuDailyCapacity.sku_id == sku_id)
    rows = session.scalars(
        query.order_by(SkuDailyCapacity.capacity_date, SkuDailyCapacity.sku_id, SkuDailyCapacity.fulfillment)
    ).all()
    return [
        SkuDailyCapacityOut(
            id=r.id,
            capacity_date=r.capacity_date.isoformat(),
            sku_id=r.sku_id,
            fulfillment=r.fulfillment,
            total_quantity=r.total_quantity,
            reserved_quantity=r.reserved_quantity,
            confirmed_quantity=r.confirmed_quantity,
            is_closed=r.is_closed,
            reason=r.reason,
        )
        for r in rows
    ]


def get_inventory(session: Session, sku_id: str) -> InventoryOut:
    row = session.scalar(select(Inventory).where(Inventory.sku_id == sku_id))
    if row is None:
        raise AppError("NOT_FOUND", "该 SKU 暂无库存记录", field="skuId")
    return InventoryOut(
        sku_id=row.sku_id,
        stock_quantity=row.stock_quantity,
        reserved_quantity=row.reserved_quantity,
        sold_quantity=row.sold_quantity,
    )


def set_inventory_stock(session: Session, *, sku_id: str, stock_quantity: int) -> InventoryOut:
    sku = session.get(ProductSku, sku_id)
    if sku is None:
        raise validation_error("SKU 不存在", field="skuId")
    if not sku.track_inventory:
        raise validation_error("该 SKU 未启用库存管理", field="skuId")
    if stock_quantity < 0:
        raise validation_error("库存不能为负数", field="stockQuantity")
    row = session.scalar(select(Inventory).where(Inventory.sku_id == sku_id).with_for_update())
    if row is None:
        row = Inventory(sku_id=sku_id, stock_quantity=stock_quantity, reserved_quantity=0, sold_quantity=0)
        session.add(row)
    else:
        if stock_quantity < row.reserved_quantity + row.sold_quantity:
            raise validation_error("库存不能小于已预占与已售出数量之和", field="stockQuantity")
        row.stock_quantity = stock_quantity
    return InventoryOut(
        sku_id=row.sku_id,
        stock_quantity=row.stock_quantity,
        reserved_quantity=row.reserved_quantity,
        sold_quantity=row.sold_quantity,
    )
