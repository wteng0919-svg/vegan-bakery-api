"""订单状态转换表与后台流转校验。

订单显式保存 payment_status / production_status / fulfillment_status 三个独立字段；
本模块只约束后台（管理员）对制作与履约状态的合法流转，顾客接口不接受这些字段。
"""

from __future__ import annotations

from app.core.errors import AppError, validation_error
from app.modules.orders.models import Order

# 后台允许的制作状态流转（取消由系统/顾客取消未支付订单时单独处理）
ADMIN_PRODUCTION_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"in_progress", "ready", "not_applicable"},
    "in_progress": {"ready"},
    "ready": set(),
    "not_applicable": set(),
    "cancelled": set(),
}

# 后台允许的履约状态流转：取决于履约方式
ADMIN_FULFILLMENT_TRANSITIONS: dict[str, dict[str, set[str]]] = {
    "pickup": {
        "unfulfilled": {"ready_for_pickup"},
        "ready_for_pickup": {"completed"},
        "completed": set(),
        "cancelled": set(),
        "out_for_delivery": set(),
        "shipped": set(),
    },
    "local_delivery": {
        "unfulfilled": {"out_for_delivery"},
        "out_for_delivery": {"completed"},
        "completed": set(),
        "cancelled": set(),
        "ready_for_pickup": set(),
        "shipped": set(),
    },
    "express": {
        "unfulfilled": {"shipped"},
        "shipped": {"completed"},
        "completed": set(),
        "cancelled": set(),
        "ready_for_pickup": set(),
        "out_for_delivery": set(),
    },
}

ALLOWED_ADMIN_FIELDS = ("productionStatus", "fulfillmentStatus")


def validate_admin_transition(
    order: Order,
    *,
    field: str,
    target: str,
    tracking_no: str | None = None,
) -> None:
    if field not in ALLOWED_ADMIN_FIELDS:
        raise validation_error("只允许修改制作状态或履约状态", field="field")
    if order.fulfillment_status == "cancelled" or order.production_status == "cancelled":
        raise AppError("INVALID_TRANSITION", "已取消订单不能继续流转", field=field)
    if order.payment_status != "paid":
        raise AppError(
            "INVALID_TRANSITION", "订单尚未支付，不能进入制作或履约流程", field=field
        )

    if field == "productionStatus":
        current = order.production_status
        allowed = ADMIN_PRODUCTION_TRANSITIONS.get(current, set())
        if target not in allowed:
            raise AppError(
                "INVALID_TRANSITION",
                f"不允许的制作状态转换：{current} → {target}",
                field=field,
            )
        return

    current = order.fulfillment_status
    allowed = ADMIN_FULFILLMENT_TRANSITIONS.get(order.fulfillment, {}).get(current, set())
    if target not in allowed:
        raise AppError(
            "INVALID_TRANSITION",
            f"不允许的履约状态转换：{current} → {target}",
            field=field,
        )
    if target == "shipped" and not (tracking_no or order.tracking_no):
        raise validation_error("发货需要填写物流单号", field="trackingNo")
