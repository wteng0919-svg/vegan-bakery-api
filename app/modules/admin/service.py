"""管理后台服务：独立管理员认证、商品/容量/订单后台操作。"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core import clock
from app.core.config import get_settings
from app.core.errors import AppError, not_found, unauthorized, validation_error
from app.core.security import create_token, verify_password
from app.modules.admin.models import AdminUser
from app.modules.admin.schemas import (
    AdminLoginIn,
    AdminProfileOut,
    AdminTokenOut,
    ProductUpdateIn,
    SkuUpdateIn,
)
from app.modules.catalog import admin_service as catalog_admin
from app.modules.catalog.schemas import AdminProductOut
from app.modules.customers.models import Customer
from app.modules.orders.models import Order, OrderEvent
from app.modules.orders.schemas import AdminOrderListOut, AdminOrderOut, OrderTransitionIn
from app.modules.orders.service import _order_load_options, serialize_admin_order
from app.modules.orders.state_machine import validate_admin_transition


def login_admin(session: Session, payload: AdminLoginIn, *, now: datetime | None = None) -> AdminTokenOut:
    admin = session.scalar(select(AdminUser).where(AdminUser.username == payload.username))
    if admin is None or not admin.is_active or not verify_password(payload.password, admin.password_hash):
        raise unauthorized("管理员账号或密码错误")
    settings = get_settings()
    token, expires_at = create_token(
        admin.username,
        "admin",
        expires_delta=timedelta(minutes=settings.admin_token_ttl_minutes),
        extra={"role": admin.role},
        now=now,
    )
    return AdminTokenOut(
        token=token,
        token_type="Bearer",
        expires_at=clock.iso_utc(expires_at) or "",
        admin=AdminProfileOut(
            id=admin.id,
            username=admin.username,
            display_name=admin.display_name,
            role=admin.role,
        ),
    )


# ----------------------------- 商品管理 -----------------------------


def admin_list_products(session: Session) -> list[AdminProductOut]:
    return catalog_admin.admin_list_products(session)


def update_product(session: Session, product_id: str, payload: ProductUpdateIn) -> AdminProductOut:
    return catalog_admin.update_product(session, product_id, payload)


def update_sku(session: Session, sku_id: str, payload: SkuUpdateIn) -> AdminProductOut:
    return catalog_admin.update_sku(session, sku_id, payload)


# ----------------------------- 订单管理 -----------------------------


def _load_admin_order(session: Session, order_no: str) -> AdminOrderOut:
    order = session.scalars(
        select(Order).where(Order.order_no == order_no).options(*_order_load_options(True))
    ).unique().one_or_none()
    if order is None:
        raise not_found("没有找到这笔订单", field="orderNo")
    customer = session.get(Customer, order.customer_id)
    return serialize_admin_order(order, customer.public_id if customer else "")


def admin_list_orders(
    session: Session,
    *,
    channel: str | None = None,
    fulfillment: str | None = None,
    payment_status: str | None = None,
    production_status: str | None = None,
    fulfillment_status: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> AdminOrderListOut:
    if limit < 1 or limit > 100:
        raise validation_error("limit 必须在 1 到 100 之间", field="limit")
    if offset < 0:
        raise validation_error("offset 不能为负数", field="offset")
    conditions = []
    if channel:
        conditions.append(Order.channel == channel)
    if fulfillment:
        conditions.append(Order.fulfillment == fulfillment)
    if payment_status:
        conditions.append(Order.payment_status == payment_status)
    if production_status:
        conditions.append(Order.production_status == production_status)
    if fulfillment_status:
        conditions.append(Order.fulfillment_status == fulfillment_status)

    total = int(
        session.scalar(select(func.count(Order.id)).where(*conditions)) or 0
    )
    orders = list(
        session.scalars(
            select(Order)
            .where(*conditions)
            .options(*_order_load_options(True))
            .order_by(Order.created_at.desc(), Order.id.desc())
            .limit(limit)
            .offset(offset)
        )
        .unique()
        .all()
    )
    customer_ids = {order.customer_id for order in orders}
    customer_map: dict[int, str] = {}
    if customer_ids:
        customer_map = {
            c.id: c.public_id
            for c in session.scalars(select(Customer).where(Customer.id.in_(customer_ids))).all()
        }
    return AdminOrderListOut(
        items=[serialize_admin_order(order, customer_map.get(order.customer_id, "")) for order in orders],
        total=total,
    )


def admin_get_order(session: Session, order_no: str) -> AdminOrderOut:
    return _load_admin_order(session, order_no)


def admin_transition_order(
    session: Session,
    *,
    order_no: str,
    payload: OrderTransitionIn,
    admin_username: str,
    now: datetime | None = None,
) -> AdminOrderOut:
    current = now or clock.utcnow()
    now_naive = clock.to_utc_naive(current)
    with session.begin():
        order = session.scalar(
            select(Order).where(Order.order_no == order_no).with_for_update()
        )
        if order is None:
            raise not_found("没有找到这笔订单", field="orderNo")
        validate_admin_transition(
            order,
            field=payload.field,
            target=payload.to,
            tracking_no=(payload.tracking_no or "").strip() or None,
        )
        if payload.field == "productionStatus":
            previous = order.production_status
            order.production_status = payload.to
            event_type = "production_status_changed"
            event_payload = {"from": previous, "to": payload.to, "note": payload.note}
        else:
            previous = order.fulfillment_status
            order.fulfillment_status = payload.to
            event_type = "fulfillment_status_changed"
            event_payload = {
                "from": previous,
                "to": payload.to,
                "note": payload.note,
                "trackingCompany": payload.tracking_company or order.tracking_company,
                "trackingNo": payload.tracking_no or order.tracking_no,
            }
            if payload.to == "shipped":
                order.shipped_at = now_naive
                if payload.tracking_company is not None:
                    order.tracking_company = payload.tracking_company.strip() or None
                if payload.tracking_no is not None:
                    order.tracking_no = payload.tracking_no.strip()
            elif payload.to == "completed":
                order.completed_at = now_naive
        order.updated_at = now_naive
        session.add(
            OrderEvent(
                order_id=order.id,
                event_type=event_type,
                actor_type="admin",
                actor_id=admin_username,
                payload=event_payload,
            )
        )
        session.flush()
    return _load_admin_order(session, order_no)


def admin_process_refund(
    session: Session, *, order_no: str, now: datetime | None = None
) -> str:
    from app.modules.payments.service import complete_mock_refund

    return complete_mock_refund(session, order_no=order_no, now=now)
