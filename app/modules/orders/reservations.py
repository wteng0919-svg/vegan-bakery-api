"""资源预占计数的底层原子操作（行锁下的释放 / 确认）。

所有操作以 SQL 条件更新执行并校验影响行数，重复调用不会重复扣减。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.modules.inventory_or_capacity.models import Inventory, SkuDailyCapacity, SlotCapacity
from app.modules.orders.models import ResourceReservation


def _reservation_sort_key(res: ResourceReservation) -> tuple[int, int | str]:
    if res.slot_capacity_id is not None:
        return (0, int(res.slot_capacity_id))
    if res.sku_daily_capacity_id is not None:
        return (1, int(res.sku_daily_capacity_id))
    return (2, res.inventory_sku_id or "")


def _held_reservations(session: Session, order_id: int) -> list[ResourceReservation]:
    rows = list(
        session.scalars(
            select(ResourceReservation).where(
                ResourceReservation.order_id == order_id,
                ResourceReservation.status == "held",
            )
        ).all()
    )
    rows.sort(key=_reservation_sort_key)
    return rows


def release_held_reservations(session: Session, order_id: int, now_naive: datetime) -> int:
    """释放订单所有 held 预占，返回实际释放数量（已释放/已确认的不会重复处理）。"""
    released = 0
    for res in _held_reservations(session, order_id):
        qty = res.quantity
        if res.slot_capacity_id is not None:
            result = session.execute(
                update(SlotCapacity)
                .where(
                    SlotCapacity.id == res.slot_capacity_id,
                    SlotCapacity.reserved_quantity >= qty,
                )
                .values(reserved_quantity=SlotCapacity.reserved_quantity - qty)
                .execution_options(synchronize_session=False)
            )
            if result.rowcount != 1:
                raise RuntimeError("slot capacity counter inconsistency on release")
        elif res.sku_daily_capacity_id is not None:
            result = session.execute(
                update(SkuDailyCapacity)
                .where(
                    SkuDailyCapacity.id == res.sku_daily_capacity_id,
                    SkuDailyCapacity.reserved_quantity >= qty,
                )
                .values(reserved_quantity=SkuDailyCapacity.reserved_quantity - qty)
                .execution_options(synchronize_session=False)
            )
            if result.rowcount != 1:
                raise RuntimeError("sku daily capacity counter inconsistency on release")
        elif res.inventory_sku_id is not None:
            result = session.execute(
                update(Inventory)
                .where(
                    Inventory.sku_id == res.inventory_sku_id,
                    Inventory.reserved_quantity >= qty,
                )
                .values(reserved_quantity=Inventory.reserved_quantity - qty)
                .execution_options(synchronize_session=False)
            )
            if result.rowcount != 1:
                raise RuntimeError("inventory counter inconsistency on release")
        res.status = "released"
        res.released_at = now_naive
        res.updated_at = now_naive
        released += 1
    session.flush()
    return released


def confirm_held_reservations(session: Session, order_id: int, now_naive: datetime) -> int:
    """支付成功后将 held 预占转为正式占用（reserved -> confirmed / sold）。"""
    confirmed = 0
    for res in _held_reservations(session, order_id):
        qty = res.quantity
        if res.slot_capacity_id is not None:
            result = session.execute(
                update(SlotCapacity)
                .where(
                    SlotCapacity.id == res.slot_capacity_id,
                    SlotCapacity.reserved_quantity >= qty,
                )
                .values(
                    reserved_quantity=SlotCapacity.reserved_quantity - qty,
                    confirmed_quantity=SlotCapacity.confirmed_quantity + qty,
                )
                .execution_options(synchronize_session=False)
            )
            if result.rowcount != 1:
                raise RuntimeError("slot capacity counter inconsistency on confirm")
        elif res.sku_daily_capacity_id is not None:
            result = session.execute(
                update(SkuDailyCapacity)
                .where(
                    SkuDailyCapacity.id == res.sku_daily_capacity_id,
                    SkuDailyCapacity.reserved_quantity >= qty,
                )
                .values(
                    reserved_quantity=SkuDailyCapacity.reserved_quantity - qty,
                    confirmed_quantity=SkuDailyCapacity.confirmed_quantity + qty,
                )
                .execution_options(synchronize_session=False)
            )
            if result.rowcount != 1:
                raise RuntimeError("sku daily capacity counter inconsistency on confirm")
        elif res.inventory_sku_id is not None:
            result = session.execute(
                update(Inventory)
                .where(
                    Inventory.sku_id == res.inventory_sku_id,
                    Inventory.reserved_quantity >= qty,
                )
                .values(
                    reserved_quantity=Inventory.reserved_quantity - qty,
                    sold_quantity=Inventory.sold_quantity + qty,
                )
                .execution_options(synchronize_session=False)
            )
            if result.rowcount != 1:
                raise RuntimeError("inventory counter inconsistency on confirm")
        res.status = "confirmed"
        res.updated_at = now_naive
        confirmed += 1
    session.flush()
    return confirmed
