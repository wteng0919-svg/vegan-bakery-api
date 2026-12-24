from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import CurrentCustomer, get_current_customer, get_db
from app.modules.checkout.schemas import CheckoutDraft
from app.modules.orders import service
from app.modules.orders.schemas import OrderOut
from app.modules.payments import service as payment_service

router = APIRouter(prefix="/orders", tags=["orders"])


@router.post(
    "",
    response_model=OrderOut,
    response_model_exclude_none=True,
    status_code=201,
    summary="创建订单（重新校验价格资格并在事务内预占容量/库存）",
)
def create_order(
    draft: CheckoutDraft,
    customer: CurrentCustomer = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> OrderOut:
    return service.create_order(
        db, draft, customer_id=customer.id, customer_public_id=customer.public_id
    )


@router.get(
    "",
    response_model=list[OrderOut],
    response_model_exclude_none=True,
    summary="我的订单列表（仅当前顾客）",
)
def list_orders(
    customer: CurrentCustomer = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> list[OrderOut]:
    return service.list_customer_orders(db, customer_id=customer.id)


@router.get(
    "/{order_no}",
    response_model=OrderOut,
    response_model_exclude_none=True,
    summary="订单详情（仅订单所有者）",
)
def get_order(
    order_no: str,
    customer: CurrentCustomer = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> OrderOut:
    return service.get_customer_order(db, order_no=order_no, customer_id=customer.id)


@router.post(
    "/{order_no}/cancel",
    response_model=OrderOut,
    response_model_exclude_none=True,
    summary="取消待支付订单并释放预占",
)
def cancel_order(
    order_no: str,
    customer: CurrentCustomer = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> OrderOut:
    return service.cancel_order(
        db,
        order_no=order_no,
        customer_id=customer.id,
        customer_public_id=customer.public_id,
    )


@router.post(
    "/{order_no}/demo-pay",
    response_model=OrderOut,
    response_model_exclude_none=True,
    summary="仅开发/测试环境可用的模拟支付（生产配置下不可用）",
)
def demo_pay_order(
    order_no: str,
    customer: CurrentCustomer = Depends(get_current_customer),
    db: Session = Depends(get_db),
) -> OrderOut:
    return payment_service.mock_pay_order(
        db, order_no=order_no, customer_id=customer.id
    )
