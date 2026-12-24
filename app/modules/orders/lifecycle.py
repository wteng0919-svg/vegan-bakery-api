"""订单预占过期清理与懒清理：worker 与下单事务共用同一套逻辑，保证幂等。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core import clock
from app.modules.orders.models import Order, OrderEvent, ResourceReservation
from app.modules.orders.reservations import release_held_reservations


def expire_order_locked(session: Session, order: Order, now: datetime) -> bool:
    """在已对 order 行加锁的前提下，将超时未支付订单转为已取消并释放预占。

    返回 True 表示本次发生了状态变化；已支付/已取消/未到期则返回 False（幂等）。
    """
    now_naive = clock.to_utc_naive(now)
    if order.payment_status != "unpaid":
        return False
    if order.fulfillment_status == "cancelled" or order.production_status == "cancelled":
        return False
    if order.reservation_expires_at is None or order.reservation_expires_at > now_naive:
        return False

    released = release_held_reservations(session, order.id, now_naive)
    order.production_status = "cancelled"
    order.fulfillment_status = "cancelled"
    order.cancel_reason = "expired"
    order.cancelled_at = now_naive
    order.updated_at = now_naive
    session.add(
        OrderEvent(
            order_id=order.id,
            event_type="order_expired",
            actor_type="system",
            actor_id=None,
            payload={"releasedReservations": released, "expiredAt": clock.iso_utc(now)},
        )
    )
    session.flush()
    return True


def release_expired_holds_for_resources(
    session: Session,
    *,
    slot_capacity_ids: list[int],
    sku_daily_capacity_ids: list[int],
    inventory_sku_ids: list[str],
    now: datetime,
) -> int:
    """在下单事务中，只清理与本次目标资源相关的已过期预占（防止 worker 未跑时被卡住）。"""
    now_naive = clock.to_utc_naive(now)
    conditions = []
    if slot_capacity_ids:
        conditions.append(ResourceReservation.slot_capacity_id.in_(list(slot_capacity_ids)))
    if sku_daily_capacity_ids:
        conditions.append(
            ResourceReservation.sku_daily_capacity_id.in_(list(sku_daily_capacity_ids))
        )
    if inventory_sku_ids:
        conditions.append(ResourceReservation.inventory_sku_id.in_(list(inventory_sku_ids)))
    if not conditions:
        return 0

    order_ids = sorted(
        {
            int(oid)
            for oid in session.scalars(
                select(ResourceReservation.order_id)
                .join(Order, Order.id == ResourceReservation.order_id)
                .where(
                    ResourceReservation.status == "held",
                    ResourceReservation.expires_at <= now_naive,
                    Order.payment_status == "unpaid",
                    Order.fulfillment_status != "cancelled",
                    or_(*conditions),
                )
                .distinct()
            ).all()
        }
    )
    changed = 0
    for order_id in order_ids:
        order = session.get(Order, order_id, with_for_update=True, populate_existing=True)
        if order is None:
            continue
        if expire_order_locked(session, order, now):
            changed += 1
    return changed


def expire_overdue_orders(session: Session, *, now: datetime | None = None, limit: int = 200) -> int:
    """独立 worker 入口：清理所有超时未支付订单；重复执行安全幂等。"""
    current = now or clock.utcnow()
    now_naive = clock.to_utc_naive(current)
    candidate_ids = list(
        session.scalars(
            select(Order.id)
            .where(
                Order.payment_status == "unpaid",
                Order.fulfillment_status != "cancelled",
                Order.reservation_expires_at.is_not(None),
                Order.reservation_expires_at <= now_naive,
            )
            .order_by(Order.reservation_expires_at, Order.id)
            .limit(limit)
        ).all()
    )
    # 结束上面的只读事务，逐个订单使用独立事务与行锁
    session.rollback()
    processed = 0
    for order_id in candidate_ids:
        with session.begin():
            order = session.get(Order, order_id, with_for_update=True, populate_existing=True)
            if order is not None and expire_order_locked(session, order, current):
                processed += 1
    return processed
