"""支付用例：开发环境模拟支付、幂等支付结果处理（含预占过期后到账异常路径）与模拟退款。"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import clock
from app.core.config import get_settings
from app.core.errors import AppError, not_found, validation_error
from app.modules.orders.lifecycle import expire_order_locked
from app.modules.orders.models import Order, OrderEvent
from app.modules.orders.reservations import confirm_held_reservations
from app.modules.orders.schemas import OrderOut
from app.modules.orders.service import load_order_by_no, serialize_order
from app.modules.payments.models import Payment, PaymentEvent, Refund


@dataclass(frozen=True)
class PaymentOutcome:
    outcome: str
    order_no: str
    payment_id: int | None = None
    refund_id: int | None = None


def _generate_no(prefix: str, now: datetime) -> str:
    date_part = clock.to_local(now).strftime("%y%m%d")
    return f"{prefix}-{date_part}-{secrets.token_hex(6).upper()}"


def _require_mock_enabled() -> None:
    if not get_settings().mock_payment_enabled:
        raise AppError("FORBIDDEN", "模拟支付在当前环境不可用", field="payment")


def _lock_customer_order(session: Session, order_no: str, customer_id: int) -> Order | None:
    return session.scalar(
        select(Order)
        .where(Order.order_no == order_no, Order.customer_id == customer_id)
        .with_for_update()
    )


def mock_pay_order(
    session: Session,
    *,
    order_no: str,
    customer_id: int,
    now: datetime | None = None,
) -> OrderOut:
    """开发/测试环境模拟支付：仅待支付且未过期的本人订单可支付；重复调用幂等。"""
    _require_mock_enabled()
    # 使用统一适配接口（MockPaymentAdapter / DisabledPaymentAdapter）
    from app.integrations.payments import get_payment_adapter

    adapter = get_payment_adapter("mock")
    current = now or clock.utcnow()
    now_naive = clock.to_utc_naive(current)
    expired_now = False

    with session.begin():
        order = _lock_customer_order(session, order_no, customer_id)
        if order is None:
            raise not_found("没有找到这笔订单，它可能不存在或已失效", field="orderNo")
        if order.fulfillment_status == "cancelled" or order.payment_status == "refunded":
            raise AppError("ORDER_CANCELLED", "订单已取消，无法进行模拟支付", field="order")
        if order.payment_status == "paid":
            pass  # 幂等：直接返回当前订单
        elif order.payment_status != "unpaid":
            raise AppError("ALREADY_PAID", "当前订单状态不支持模拟支付", field="order")
        elif order.reservation_expires_at is not None and order.reservation_expires_at <= now_naive:
            # 预占已过期：先释放资源并取消订单，再提示顾客重新下单
            expire_order_locked(session, order, current)
            expired_now = True
        else:
            intent = adapter.create_payment(
                order_no=order.order_no, amount_cents=order.total_cents, description="模拟支付"
            )
            txn_id = f"{intent.provider.upper()}-{secrets.token_hex(8).upper()}"
            payment = Payment(
                payment_no=_generate_no("PAY", current),
                order_id=order.id,
                provider="mock",
                status="succeeded",
                amount_cents=order.total_cents,
                provider_transaction_id=txn_id,
                idempotency_key=f"mock-pay:{order.order_no}",
                raw_payload={"simulated": True},
                succeeded_at=now_naive,
                created_at=now_naive,
                updated_at=now_naive,
            )
            session.add(payment)
            session.flush()
            confirm_held_reservations(session, order.id, now_naive)
            order.payment_status = "paid"
            order.paid_at = now_naive
            order.updated_at = now_naive
            session.add(
                PaymentEvent(
                    provider="mock",
                    event_id=f"mockpay:{payment.payment_no}",
                    event_type="payment.succeeded",
                    order_no=order.order_no,
                    payment_id=payment.id,
                    payload={"simulated": True},
                    processed_at=now_naive,
                    created_at=now_naive,
                )
            )
            session.add(
                OrderEvent(
                    order_id=order.id,
                    event_type="payment_succeeded",
                    actor_type="payment_provider",
                    actor_id="mock",
                    payload={
                        "provider": "mock",
                        "simulated": True,
                        "paymentNo": payment.payment_no,
                        "amountCents": payment.amount_cents,
                    },
                )
            )
            session.flush()

    if expired_now:
        raise AppError("ORDER_CANCELLED", "订单已超时取消，请重新下单", field="order")
    reloaded = load_order_by_no(session, order_no, customer_id=customer_id)
    assert reloaded is not None
    return serialize_order(reloaded)


def _handle_payment_tx(
    session: Session,
    *,
    provider: str,
    event_id: str,
    order_no: str,
    amount_cents: int,
    provider_transaction_id: str,
    payload: dict | None,
    current: datetime,
) -> PaymentOutcome:
    now_naive = clock.to_utc_naive(current)
    outcome = PaymentOutcome(outcome="noop", order_no=order_no)
    with session.begin():
        event = PaymentEvent(
            provider=provider,
            event_id=event_id,
            event_type="payment.succeeded",
            order_no=order_no,
            payload=payload,
            created_at=now_naive,
        )
        session.add(event)
        # 同 (provider, event_id) 重复到达时在此被唯一约束拦截
        session.flush()

        order = session.scalar(
            select(Order).where(Order.order_no == order_no).with_for_update()
        )
        if order is None:
            raise not_found("订单不存在", field="orderNo")
        if amount_cents != order.total_cents:
            raise validation_error("支付金额与订单金额不一致", field="amountCents")

        existing_payment = session.scalar(
            select(Payment).where(
                Payment.provider == provider,
                Payment.provider_transaction_id == provider_transaction_id,
            )
        )
        if existing_payment is not None:
            event.payment_id = existing_payment.id
            event.processed_at = now_naive
            event.payload = {**(payload or {}), "_result": "duplicate_payment"}
            outcome = PaymentOutcome("duplicate_payment", order_no, existing_payment.id)
            session.flush()
            return outcome

        if order.payment_status == "paid":
            event.processed_at = now_naive
            event.payload = {**(payload or {}), "_result": "already_paid"}
            outcome = PaymentOutcome("already_paid", order_no, None)
            session.flush()
            return outcome

        overdue = (
            order.reservation_expires_at is not None
            and order.reservation_expires_at <= now_naive
        )
        closed = order.fulfillment_status == "cancelled" or order.payment_status in (
            "refunding",
            "refunded",
        )
        if closed or overdue:
            if not closed:
                # 预占已过期但 worker 尚未清理：先释放预占并取消订单，不恢复任何容量
                expire_order_locked(session, order, current)
            # 支付在订单取消 / 预占过期后到达：记录收款并创建待退款单，绝不复活容量
            payment = Payment(
                payment_no=_generate_no("PAY", current),
                order_id=order.id,
                provider=provider,
                status="refund_pending",
                amount_cents=order.total_cents,
                provider_transaction_id=provider_transaction_id,
                idempotency_key=f"notify:{provider}:{event_id}",
                raw_payload=payload,
                succeeded_at=now_naive,
                created_at=now_naive,
                updated_at=now_naive,
            )
            session.add(payment)
            session.flush()
            refund = Refund(
                refund_no=_generate_no("RFD", current),
                payment_id=payment.id,
                order_id=order.id,
                amount_cents=payment.amount_cents,
                status="pending",
                reason="支付在订单取消或预占过期后到达，需原路退回",
                created_at=now_naive,
            )
            session.add(refund)
            session.flush()
            if order.payment_status in ("unpaid", "refunding"):
                order.payment_status = "refunding"
            order.updated_at = now_naive
            session.add(
                OrderEvent(
                    order_id=order.id,
                    event_type="payment_after_close",
                    actor_type="payment_provider",
                    actor_id=provider,
                    payload={
                        "paymentNo": payment.payment_no,
                        "providerTransactionId": provider_transaction_id,
                        "refundNo": refund.refund_no,
                        "amountCents": payment.amount_cents,
                    },
                )
            )
            event.payment_id = payment.id
            event.processed_at = now_naive
            outcome = PaymentOutcome("refund_pending", order_no, payment.id, refund.id)
            session.flush()
            return outcome

        # 正常支付成功：预占转正式占用
        payment = Payment(
            payment_no=_generate_no("PAY", current),
            order_id=order.id,
            provider=provider,
            status="succeeded",
            amount_cents=order.total_cents,
            provider_transaction_id=provider_transaction_id,
            idempotency_key=f"notify:{provider}:{event_id}",
            raw_payload=payload,
            succeeded_at=now_naive,
            created_at=now_naive,
            updated_at=now_naive,
        )
        session.add(payment)
        session.flush()
        confirm_held_reservations(session, order.id, now_naive)
        order.payment_status = "paid"
        order.paid_at = now_naive
        order.updated_at = now_naive
        session.add(
            OrderEvent(
                order_id=order.id,
                event_type="payment_succeeded",
                actor_type="payment_provider",
                actor_id=provider,
                payload={
                    "provider": provider,
                    "paymentNo": payment.payment_no,
                    "providerTransactionId": provider_transaction_id,
                    "amountCents": payment.amount_cents,
                },
            )
        )
        event.payment_id = payment.id
        event.processed_at = now_naive
        outcome = PaymentOutcome("paid", order_no, payment.id)
        session.flush()
    return outcome


def handle_payment_success(
    session: Session,
    *,
    provider: str,
    event_id: str,
    order_no: str,
    amount_cents: int,
    provider_transaction_id: str,
    payload: dict | None = None,
    now: datetime | None = None,
) -> PaymentOutcome:
    """处理支付成功通知/回调；按 (provider, event_id) 与渠道交易号双重幂等。"""
    if provider == "mock":
        _require_mock_enabled()
    elif provider != "wechat":
        raise validation_error("未知的支付渠道", field="provider")
    else:
        # 微信支付尚未接入凭据
        raise AppError("FORBIDDEN", "微信支付尚未接入（缺少商户凭据）", field="payment")

    current = now or clock.utcnow()
    try:
        return _handle_payment_tx(
            session,
            provider=provider,
            event_id=event_id,
            order_no=order_no,
            amount_cents=amount_cents,
            provider_transaction_id=provider_transaction_id,
            payload=payload,
            current=current,
        )
    except IntegrityError:
        session.rollback()
        existing_event = session.scalar(
            select(PaymentEvent).where(
                PaymentEvent.provider == provider, PaymentEvent.event_id == event_id
            )
        )
        if existing_event is not None:
            return PaymentOutcome(
                outcome="duplicate_event",
                order_no=order_no,
                payment_id=existing_event.payment_id,
            )
        existing_payment = session.scalar(
            select(Payment).where(
                Payment.provider == provider,
                Payment.provider_transaction_id == provider_transaction_id,
            )
        )
        if existing_payment is not None:
            return PaymentOutcome(
                outcome="duplicate_payment",
                order_no=order_no,
                payment_id=existing_payment.id,
            )
        raise


def complete_mock_refund(
    session: Session, *, order_no: str, now: datetime | None = None
) -> str:
    """开发/测试环境处理待退款单（模拟原路退回），重复调用幂等且不会重复退款。"""
    _require_mock_enabled()
    current = now or clock.utcnow()
    now_naive = clock.to_utc_naive(current)
    with session.begin():
        order = session.scalar(
            select(Order).where(Order.order_no == order_no).with_for_update()
        )
        if order is None:
            raise not_found("没有找到这笔订单", field="orderNo")
        refund = session.scalar(
            select(Refund)
            .where(Refund.order_id == order.id, Refund.status == "pending")
            .with_for_update()
        )
        if refund is None:
            if order.payment_status == "refunded":
                return "already_refunded"
            raise AppError("INVALID_TRANSITION", "当前订单没有待处理的退款", field="order")
        payment = session.scalar(
            select(Payment).where(Payment.id == refund.payment_id).with_for_update()
        )
        if payment is None:
            raise RuntimeError("refund payment missing")
        refund.status = "succeeded"
        refund.processed_at = now_naive
        refund.provider_refund_id = f"MOCK-REFUND-{payment.payment_no}"
        payment.status = "refunded"
        payment.updated_at = now_naive
        order.payment_status = "refunded"
        order.updated_at = now_naive
        session.add(
            OrderEvent(
                order_id=order.id,
                event_type="refund_completed",
                actor_type="system",
                actor_id="mock",
                payload={
                    "refundNo": refund.refund_no,
                    "paymentNo": payment.payment_no,
                    "amountCents": refund.amount_cents,
                    "simulated": True,
                },
            )
        )
        session.flush()
    return "refunded"
